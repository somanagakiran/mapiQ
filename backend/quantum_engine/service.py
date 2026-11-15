"""Request parsing and solver orchestration (framework-independent)."""
from __future__ import annotations

import math
import time
from typing import Callable, Optional

import numpy as np

from . import classical
from .devices import NOISY_MAX_QUBITS, get_device
from .encodings import COMPACT_MAX_FREE, ONEHOT_MAX_FREE, make_encoding
from .hybrid import solve_hybrid
from .problem import TRANSPORT_PROFILES, RoutingProblem, haversine_matrix, travel_minutes
from .qaoa import FastQAOASimulator, QAOAConfig, energy_landscape, solve_qaoa

MAX_LOCATIONS = 30
QAOA_FIELDS = {"encoding", "mixer", "reps", "objective", "cvar_alpha", "maxiter",
               "restarts", "shots", "penalty_factor", "seed"}


class BadRequest(ValueError):
    pass


def _num(x, name):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be a number")
    if not math.isfinite(v):
        raise BadRequest(f"{name} must be finite")
    return v


def parse_problem(data: dict) -> tuple[RoutingProblem, dict]:
    locs = data.get("locations")
    if not isinstance(locs, list) or not 2 <= len(locs) <= MAX_LOCATIONS:
        raise BadRequest(f"'locations' must be a list of 2..{MAX_LOCATIONS} points")
    clean = []
    for i, loc in enumerate(locs):
        if not isinstance(loc, dict):
            raise BadRequest(f"location {i} must be an object")
        lat = _num(loc.get("lat"), f"locations[{i}].lat")
        lng = _num(loc.get("lng", loc.get("lon")), f"locations[{i}].lng")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise BadRequest(f"location {i} has invalid coordinates")
        name = str(loc.get("name") or f"Stop {i}")[:120]
        clean.append({"lat": lat, "lng": lng, "name": name})

    transport = data.get("transport", "driving")
    if transport not in TRANSPORT_PROFILES:
        raise BadRequest(f"transport must be one of {sorted(TRANSPORT_PROFILES)}")
    round_trip = bool(data.get("round_trip", False))
    if not round_trip and len(clean) < 2:
        raise BadRequest("open route needs at least 2 locations")

    matrix = data.get("distance_matrix")
    if matrix is not None:
        try:
            D = np.array(matrix, dtype=float)
        except (TypeError, ValueError):
            raise BadRequest("distance_matrix must be numeric")
        if D.shape != (len(clean), len(clean)) or not np.all(np.isfinite(D)) or np.any(D < 0):
            raise BadRequest("distance_matrix must be an n x n matrix of non-negative km")
        source = str(data.get("distance_source") or "client road network")[:60]
    else:
        D = haversine_matrix(clean, TRANSPORT_PROFILES[transport]["detour_factor"])
        source = "great-circle x detour factor"

    problem = RoutingProblem(D, start=0, end=None if not round_trip else 0,
                             round_trip=round_trip, names=[c["name"] for c in clean])
    meta = {"locations": clean, "transport": transport, "traffic": bool(data.get("traffic", False)),
            "distance_source": source}
    return problem, meta


def parse_qaoa_config(data: dict) -> QAOAConfig:
    raw = data.get("qaoa") or {}
    if not isinstance(raw, dict):
        raise BadRequest("'qaoa' must be an object")
    kwargs = {k: v for k, v in raw.items() if k in QAOA_FIELDS}
    try:
        return QAOAConfig(**kwargs).validate()
    except (TypeError, ValueError) as e:
        raise BadRequest(str(e))


def choose_solver(problem: RoutingProblem, requested: str, device: str, cfg: QAOAConfig) -> str:
    k = len(problem.free_nodes)
    limit = ONEHOT_MAX_FREE if cfg.encoding == "onehot" else COMPACT_MAX_FREE
    if device == "noisy" and cfg.encoding == "compact":
        # keep within the noisy-simulation qubit budget
        while limit > 1 and math.ceil(math.log2(math.factorial(limit))) > NOISY_MAX_QUBITS:
            limit -= 1
    if device == "noisy" and cfg.encoding == "onehot":
        limit = min(limit, int(math.isqrt(NOISY_MAX_QUBITS)))
    if requested == "auto":
        if k < 2:
            return "classical"
        return "qaoa" if k <= limit else "hybrid"
    if requested == "qaoa" and k > limit:
        raise BadRequest(f"{k} free stops is too many for a single {cfg.encoding} QAOA circuit "
                         f"on '{device}' (max {limit}); use solver 'hybrid' or 'auto'")
    if requested not in ("qaoa", "hybrid", "classical"):
        raise BadRequest("solver must be auto | qaoa | hybrid | classical")
    return requested


def _legs(problem, route, meta):
    out = []
    for a, b in zip(route[:-1], route[1:]):
        km = float(problem.distances[a, b])
        out.append({"from": int(a), "to": int(b), "km": km,
                    "minutes": travel_minutes(km, meta["transport"], meta["traffic"])})
    return out


def run_solve(data: dict, progress: Optional[Callable[[dict], None]] = None) -> dict:
    """Validate a request and run the requested solver end to end."""
    t0 = time.perf_counter()
    problem, meta = parse_problem(data)
    cfg = parse_qaoa_config(data)
    device_kind = data.get("device", "aer")
    if device_kind not in ("aer", "noisy", "ibm"):
        raise BadRequest("device must be aer | noisy | ibm")
    solver = choose_solver(problem, data.get("solver", "auto"), device_kind, cfg)
    emit = progress or (lambda _: None)

    emit({"stage": "baselines"})
    bench = classical.benchmark(problem)
    optimum = bench.get("exact", {}).get("cost_km")

    quantum = None
    if solver == "classical":
        best = bench.get("exact") or bench["2opt"]
        route, cost = best["route"], best["cost_km"]
    else:
        emit({"stage": "connecting", "device": device_kind})
        try:
            if solver == "qaoa":
                enc_probe = make_encoding(problem, cfg.encoding, cfg.mixer, cfg.penalty_factor)
                qubits = enc_probe.num_qubits
            else:
                qubits = 5
            device = get_device(device_kind, data.get("backend_name") or None, min_qubits=qubits)
        except ValueError as e:
            raise BadRequest(str(e))
        if hasattr(device, "on_submit"):   # real hardware: surface the IBM job id
            device.on_submit = lambda jid: emit({"stage": "queued_on_hardware",
                                                 "device": device.name, "ibm_job_id": jid})
        if solver == "qaoa":
            quantum = solve_qaoa(problem, cfg, device, emit, optimal_cost=optimum)
        else:
            hyb = data.get("hybrid") or {}
            quantum = solve_hybrid(problem, cfg, device,
                                   window=int(hyb.get("window", 4)),
                                   classical_moves=bool(hyb.get("classical_moves", True)),
                                   progress=emit)
        route, cost = quantum["route"], quantum["cost_km"]

    minutes = travel_minutes(cost, meta["transport"], meta["traffic"])
    comparison = {}
    for name, b in bench.items():
        comparison[name] = {"cost_km": b["cost_km"], "runtime_ms": b["runtime_ms"],
                            "gap_pct": (cost - b["cost_km"]) / b["cost_km"] * 100 if b["cost_km"] else 0.0}
    return {
        "solver": solver,
        "problem": {"stops": problem.n, "free_stops": len(problem.free_nodes),
                    "round_trip": problem.round_trip, "valid_routes": math.factorial(len(problem.free_nodes)),
                    "transport": meta["transport"], "traffic": meta["traffic"],
                    "distance_source": meta["distance_source"]},
        "locations": meta["locations"],
        "solution": {"route": [int(x) for x in route], "names": [problem.names[i] for i in route],
                     "cost_km": cost, "minutes": minutes, "legs": _legs(problem, route, meta),
                     "is_optimal": bool(optimum is not None and cost <= optimum + 1e-9),
                     "optimal_cost_km": optimum},
        "quantum": quantum,
        "benchmark": bench,
        "comparison": comparison,
        "timing_ms": (time.perf_counter() - t0) * 1000,
    }


def run_landscape(data: dict) -> dict:
    problem, _ = parse_problem(data)
    cfg = parse_qaoa_config(data)
    try:
        enc = make_encoding(problem, cfg.encoding, cfg.mixer, cfg.penalty_factor)
    except ValueError as e:
        raise BadRequest(str(e))
    if enc.num_qubits > 12:
        raise BadRequest("landscape scans are limited to 12 qubits")
    sim = FastQAOASimulator(enc)
    out = energy_landscape(sim, int(data.get("resolution", 40)))
    out["encoding"] = enc.describe()
    return out
