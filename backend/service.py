"""Request validation and orchestration on top of qroute."""
from __future__ import annotations

import math
import os
import time
from typing import Callable, Optional

import numpy as np
import qroute
from qroute import (PlacementProblem, QAOASolver, RoutingProblem, haversine_km,
                    placement_baselines, routing_baselines, solve_qlns)
from qroute.encodings import encode
from qroute.simulator import QAOASimulator

import chips

MAX_STOPS = 30
MAX_SITES = 14
MAX_DEMAND = 400
NOISY_MAX_QUBITS = int(os.environ.get("QMP_NOISY_MAX_QUBITS", "12"))
CHIP_MAX_SITES = int(os.environ.get("QMP_CHIP_MAX_SITES", "8"))   # coverage on real-chip noise: keep it interactive
TRANSPORT = {  # speed km/h, congestion factor, detour factor (road vs straight line)
    "driving": (40.0, 1.25, 1.30), "cycling": (15.0, 1.05, 1.20), "walking": (5.0, 1.0, 1.15)}
QAOA_FIELDS = {"reps", "objective", "cvar_alpha", "restarts", "maxiter", "shots", "encoding", "cost_gate"}


class BadRequest(ValueError):
    pass


# ------------------------------------------------------------------ parsing
def _num(x, name):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be a number")
    if not math.isfinite(v):
        raise BadRequest(f"{name} must be finite")
    return v


def _points(raw, name, lo, hi, weighted=False):
    if not isinstance(raw, list) or not lo <= len(raw) <= hi:
        raise BadRequest(f"'{name}' must be a list of {lo}..{hi} points")
    out = []
    for i, p in enumerate(raw):
        if not isinstance(p, dict):
            raise BadRequest(f"{name}[{i}] must be an object")
        lat, lng = _num(p.get("lat"), f"{name}[{i}].lat"), _num(p.get("lng"), f"{name}[{i}].lng")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise BadRequest(f"{name}[{i}] has invalid coordinates")
        item = {"lat": lat, "lng": lng, "name": str(p.get("name") or f"{name} {i}")[:120]}
        if weighted:
            w = _num(p.get("weight", 1), f"{name}[{i}].weight")
            if w < 0:
                raise BadRequest("weights must be non-negative")
            item["weight"] = w
        out.append(item)
    return out


def _matrix(raw, shape, name):
    try:
        M = np.array(raw, dtype=float)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be numeric")
    if M.shape != shape or not np.all(np.isfinite(M)) or np.any(M < 0):
        raise BadRequest(f"{name} must be a {shape[0]}x{shape[1]} matrix of non-negative numbers")
    return M


def _transport(data):
    t = data.get("transport", "driving")
    if t not in TRANSPORT:
        raise BadRequest(f"transport must be one of {sorted(TRANSPORT)}")
    return t


def qaoa_solver(data) -> QAOASolver:
    raw = data.get("qaoa") or {}
    if not isinstance(raw, dict):
        raise BadRequest("'qaoa' must be an object")
    kw = {k: v for k, v in raw.items() if k in QAOA_FIELDS}
    try:
        kw = {"reps": int(kw.get("reps", 3)), "objective": kw.get("objective", "cvar"),
              "cvar_alpha": float(kw.get("cvar_alpha", 0.25)),
              "restarts": int(min(max(int(kw.get("restarts", 4)), 1), 10)),
              "maxiter": int(min(max(int(kw.get("maxiter", 200)), 10), 1000)),
              "shots": int(min(max(int(kw.get("shots", 2048)), 64), 20000)),
              "encoding": kw.get("encoding", "auto"), "cost_gate": kw.get("cost_gate", "auto")}
        if not 1 <= kw["reps"] <= 6:
            raise ValueError("reps must be 1..6")
        return QAOASolver(**kw)
    except (TypeError, ValueError) as e:
        raise BadRequest(str(e))


# ------------------------------------------------------------------ devices
def device_info(data) -> tuple:
    """-> (kind, name) where kind is aer | chip | ibm.

    ``chip:<ibm_name>`` simulates the run with a real IBM processor's layout and
    measured error rates; ``ibm[:<name>]`` runs on the live processor."""
    dev = str(data.get("device", "aer"))
    if dev == "aer":
        return "aer", "aer_simulator"
    if dev.startswith(("chip:", "fake:")):
        name = dev.split(":", 1)[1]
        if chips.model_class(name) is None:
            raise BadRequest(f"unknown IBM processor {name!r}")
        return "chip", chips.public_name(name)
    if dev == "ibm" or dev.startswith("ibm:"):
        return "ibm", dev.split(":", 1)[1] if ":" in dev else None
    raise BadRequest("device must be 'aer', 'chip:<ibm_name>' or 'ibm[:<backend>]'")


def ibm_configured() -> bool:
    if os.environ.get("QISKIT_IBM_TOKEN"):
        return True
    try:
        from qiskit_ibm_runtime import QiskitRuntimeService
        return bool(QiskitRuntimeService.saved_accounts())
    except Exception:
        return False


def ibm_service():
    from qiskit_ibm_runtime import QiskitRuntimeService
    token = os.environ.get("QISKIT_IBM_TOKEN")
    if token:
        return QiskitRuntimeService(channel="ibm_quantum_platform", token=token,
                                    instance=os.environ.get("QISKIT_IBM_INSTANCE"))
    return QiskitRuntimeService()


def make_sampler(kind, name, qubits, seed=7):
    if kind == "aer":
        from qiskit_aer.primitives import SamplerV2
        return SamplerV2(seed=seed), None
    from qiskit_ibm_runtime import SamplerV2
    if kind == "chip":
        if qubits > NOISY_MAX_QUBITS:
            raise BadRequest(f"real-chip noise simulation is limited to {NOISY_MAX_QUBITS} qubits "
                             f"(this circuit needs {qubits}); use fewer stops/sites or the ideal simulator")
        backend = chips.fake_backend(name)
        s = SamplerV2(mode=backend)
        s.options.simulator.seed_simulator = seed
        return s, backend
    if not ibm_configured():
        raise BadRequest("IBM Quantum is not configured on the server (set QISKIT_IBM_TOKEN or save an account)")
    service = ibm_service()
    backend = service.backend(name) if name else service.least_busy(operational=True, simulator=False,
                                                                     min_num_qubits=qubits)
    s = SamplerV2(mode=backend)
    s.options.dynamical_decoupling.enable = True
    s.options.dynamical_decoupling.sequence_type = "XpXm"
    s.options.twirling.enable_gates = True
    return s, backend


# ------------------------------------------------------------------ helpers
def _quantum_payload(res, enc_qubits) -> dict:
    d = res.to_dict()
    d["qasm3"] = res.qasm() if enc_qubits <= 16 else None
    d["backend"] = chips.public_name(d["backend"]) if d.get("backend", "").startswith("fake") else d.get("backend")
    d["backend_label"] = "Quantum simulator" if d["backend"] == "aer_simulator" else chips.label(d["backend"])
    # keep the payload small: counts only for the 256 most frequent outcomes
    top = sorted(d["counts"].items(), key=lambda kv: -kv[1])[:256]
    d["counts"] = {str(k): v for k, v in top}
    d["history"] = d["history"][-2000:]
    return d


SKIP_OPS = {"barrier", "delay"}


def execution_replay(isa, backend, max_layers: int = 2500) -> Optional[dict]:
    """The compiled circuit as layers of gates on *physical* qubits, plus the
    estimated success probability (ESP): the product of (1 - error) of every
    gate and measurement, taken from the backend's calibration."""
    if backend is None or isa is None:
        return None
    from qiskit.converters import circuit_to_dag
    target = backend.target
    layers, esp, counts = [], 1.0, {}
    for layer in circuit_to_dag(isa).layers():
        ops = []
        for node in layer["graph"].op_nodes():
            name = node.op.name
            if name in SKIP_OPS:
                continue
            qs = [isa.find_bit(q).index for q in node.qargs]
            ops.append([name, qs])
            counts[name] = counts.get(name, 0) + 1
            try:
                props = target[name].get(tuple(qs))
                if props is not None and props.error is not None:
                    esp *= max(0.0, 1.0 - props.error)
            except KeyError:
                pass
        if ops:
            layers.append(ops)
        if len(layers) >= max_layers:
            break
    return {"layers": layers, "esp": esp, "gate_counts": counts, "truncated": len(layers) >= max_layers}


def _diagram(solver, enc) -> Optional[str]:
    try:
        qc = solver.bind(solver.ansatz(enc, measure=False), [0.5] * solver.reps, [0.5] * solver.reps)
        return str(qc.draw(output="text", fold=-1, idle_wires=False))
    except Exception:
        return None


# ------------------------------------------------------------------ routing
def parse_route(data):
    stops = _points(data.get("stops"), "stops", 2, MAX_STOPS)
    transport = _transport(data)
    round_trip = bool(data.get("round_trip", False))
    if round_trip and len(stops) < 3:
        raise BadRequest("a round trip needs at least 3 stops")
    n = len(stops)
    if data.get("distance_matrix") is not None:
        D = _matrix(data["distance_matrix"], (n, n), "distance_matrix")
        source = str(data.get("distance_source") or "client road network")[:80]
    else:
        detour = TRANSPORT[transport][2]
        D = np.array([[haversine_km(a["lat"], a["lng"], b["lat"], b["lng"]) * detour for b in stops] for a in stops])
        source = f"great-circle distance x {detour} detour factor"
    problem = RoutingProblem(D, start=0, round_trip=round_trip, names=[s["name"] for s in stops])
    return problem, {"stops": stops, "transport": transport, "traffic": bool(data.get("traffic", False)),
                     "distance_source": source}


def minutes(km, transport, traffic):
    speed, congestion, _ = TRANSPORT[transport]
    return km / speed * 60 * (congestion if traffic else 1.0)


def route_plan(data):
    """Validate synchronously; returns (problem, meta, solver, mode, device)."""
    problem, meta = parse_route(data)
    solver = qaoa_solver(data)
    kind, name = device_info(data)
    k = len(problem.free_nodes)
    mode = data.get("solver", "auto")
    if mode not in ("auto", "qaoa", "qlns", "classical"):
        raise BadRequest("solver must be auto | qaoa | qlns | classical")
    single_limit = 6 if kind != "aer" else 7
    if mode == "auto":
        mode = "classical" if k < 2 else ("qaoa" if k <= single_limit else "qlns")
    if mode == "qaoa":
        if k < 2:
            raise BadRequest("nothing to optimise: fewer than 2 stops between start and end")
        try:
            enc = solver.encode(problem)
        except ValueError as e:
            raise BadRequest(f"{e}; use solver 'qlns' for larger trips")
        if kind == "chip" and enc.num_qubits > NOISY_MAX_QUBITS:
            raise BadRequest(f"{enc.num_qubits} qubits exceeds the noise-model limit of {NOISY_MAX_QUBITS}")
    return problem, meta, solver, mode, (kind, name)


def _emitter(progress, kind):
    """Forward progress; a job id is only meaningful (and shown) for IBM hardware."""
    emit = progress or (lambda _: None)
    return lambda p: emit({k: v for k, v in p.items() if not (k == "job_id" and kind != "ibm")})


def _only_ibm_job(payload: dict, kind: str) -> dict:
    if kind != "ibm":
        payload["job_id"] = None
    return payload


def run_route(data, progress: Optional[Callable] = None) -> dict:
    t0 = time.perf_counter()
    problem, meta, solver, mode, (kind, name) = route_plan(data)
    emit = _emitter(progress, kind)
    emit({"stage": "baselines"})
    base = routing_baselines(problem)
    exact = base.get("exact", {}).get("cost")
    quantum = None
    if mode == "classical":
        best = base.get("exact") or base["2opt"]
        route, cost = best["route"], best["cost"]
    elif mode == "qaoa":
        enc = solver.encode(problem)
        sampler, backend = make_sampler(kind, name, enc.num_qubits)
        res = solver.solve(problem, sampler=sampler, progress=emit)
        quantum = _only_ibm_job({"type": "qaoa", **_quantum_payload(res, enc.num_qubits), "diagram": _diagram(solver, enc),
                                  "replay": execution_replay(res.isa_circuit, backend)}, kind)
        route, cost = res.solution, res.objective
    else:
        sampler, backend = make_sampler(kind, name, 5)
        small = QAOASolver(reps=solver.reps, restarts=2, maxiter=150, shots=min(solver.shots, 1024))
        res = solve_qlns(problem, small, sampler=sampler,
                         classical_moves=bool((data.get("qlns") or {}).get("classical_moves", True)),
                         progress=emit)
        quantum = {"type": "qlns", **res.to_dict()}
        route, cost = res.route, res.cost
    legs = [{"from": int(a), "to": int(b), "km": float(problem.costs[a, b]),
             "minutes": minutes(float(problem.costs[a, b]), meta["transport"], meta["traffic"])}
            for a, b in zip(route[:-1], route[1:])]
    return {
        "kind": "route", "mode": mode, "device": {"kind": kind, "name": name or "least busy"},
        "stops": meta["stops"], "transport": meta["transport"], "distance_source": meta["distance_source"],
        "round_trip": problem.round_trip, "free_stops": len(problem.free_nodes),
        "valid_routes": math.factorial(len(problem.free_nodes)),
        "solution": {"route": [int(x) for x in route], "names": [problem.names[i] for i in route],
                     "km": cost, "minutes": minutes(cost, meta["transport"], meta["traffic"]), "legs": legs,
                     "optimal_km": exact, "is_optimal": exact is not None and cost <= exact + 1e-9},
        "baselines": base, "quantum": quantum,
        "versions": {"qroute": qroute.__version__}, "timing_ms": (time.perf_counter() - t0) * 1e3,
    }


# ------------------------------------------------------------------ placement
def parse_place(data):
    sites = _points(data.get("sites"), "sites", 3, MAX_SITES)
    demand = _points(data.get("demand"), "demand", 1, MAX_DEMAND, weighted=True)
    transport = _transport(data)
    k = int(_num(data.get("k", 3), "k"))
    if not 1 <= k < len(sites):
        raise BadRequest("k must be between 1 and the number of sites minus one")
    radius = _num(data.get("radius_min", 8), "radius_min")
    if not 0 < radius <= 240:
        raise BadRequest("radius_min must be in (0, 240]")
    shape = (len(demand), len(sites))
    if data.get("travel_minutes") is not None:
        T = _matrix(data["travel_minutes"], shape, "travel_minutes")
        source = str(data.get("travel_source") or "client road network")[:80]
    else:
        speed, _, detour = TRANSPORT[transport]
        T = np.array([[haversine_km(d["lat"], d["lng"], s["lat"], s["lng"]) * detour / speed * 60
                       for s in sites] for d in demand])
        source = f"great-circle distance x {detour} at {speed:.0f} km/h"
    w = np.array([d["weight"] for d in demand])
    if w.sum() <= 0:
        raise BadRequest("total demand weight must be positive")
    problem = PlacementProblem(T, w, k=k, radius=radius, site_names=[s["name"] for s in sites],
                               demand_names=[d["name"] for d in demand])
    return problem, {"sites": sites, "demand": demand, "transport": transport, "travel_source": source}


def place_plan(data):
    problem, meta = parse_place(data)
    solver = qaoa_solver(data)
    kind, name = device_info(data)
    mode = data.get("solver", "qaoa")
    if mode not in ("qaoa", "classical"):
        raise BadRequest("solver must be qaoa | classical")
    if kind == "chip" and problem.n_sites > CHIP_MAX_SITES:
        raise BadRequest(f"Simulating a real chip's noise for {problem.n_sites} sites takes several minutes, and at that circuit size "
                         f"(hundreds of two-qubit gates) the noise erases the result anyway. Use the quantum simulator, "
                         f"or remove candidate sites until {CHIP_MAX_SITES} remain.")
    if kind == "chip" and problem.n_sites > NOISY_MAX_QUBITS:
        raise BadRequest(f"{problem.n_sites} sites = {problem.n_sites} qubits exceeds the noise-model limit of {NOISY_MAX_QUBITS}")
    return problem, meta, solver, mode, (kind, name)


def run_place(data, progress: Optional[Callable] = None) -> dict:
    t0 = time.perf_counter()
    problem, meta, solver, mode, (kind, name) = place_plan(data)
    emit = _emitter(progress, kind)
    emit({"stage": "baselines"})
    base = placement_baselines(problem)
    best_cov = base.get("exact", base["greedy"])["covered_weight"]
    quantum = None
    if mode == "classical":
        sites = base.get("exact", base["greedy"])["sites"]
    else:
        enc = solver.encode(problem)
        sampler, backend = make_sampler(kind, name, enc.num_qubits)
        res = solver.solve(problem, sampler=sampler, progress=emit)
        quantum = _only_ibm_job({"type": "qaoa", **_quantum_payload(res, enc.num_qubits), "diagram": _diagram(solver, enc),
                                  "replay": execution_replay(res.isa_circuit, backend)}, kind)
        sites = res.solution
    T = problem.travel[:, sites]
    nearest = T.argmin(axis=1)
    return {
        "kind": "place", "mode": mode, "device": {"kind": kind, "name": name or "least busy"},
        "sites": meta["sites"], "demand": meta["demand"], "k": problem.k, "radius_min": problem.radius,
        "transport": meta["transport"], "travel_source": meta["travel_source"],
        "valid_choices": math.comb(problem.n_sites, problem.k),
        "solution": {"sites": [int(i) for i in sites], "names": [problem.site_names[i] for i in sites],
                     "covered_weight": problem.covered_weight(sites), "coverage": problem.coverage(sites),
                     "total_weight": float(problem.weights.sum()), "mean_minutes": problem.mean_nearest(sites),
                     "is_optimal": problem.covered_weight(sites) >= best_cov - 1e-9,
                     "assignment": [{"site": int(sites[j]), "minutes": float(T[d, j]),
                                     "covered": bool(T[d, j] <= problem.radius)} for d, j in enumerate(nearest)]},
        "baselines": base, "quantum": quantum,
        "versions": {"qroute": qroute.__version__}, "timing_ms": (time.perf_counter() - t0) * 1e3,
    }


# ------------------------------------------------------------------ landscape
def run_landscape(data) -> dict:
    kind = data.get("kind", "route")
    problem = parse_route(data)[0] if kind == "route" else parse_place(data)[0]
    solver = qaoa_solver(data)
    try:
        enc = solver.encode(problem)
    except ValueError as e:
        raise BadRequest(str(e))
    if enc.num_qubits > 14:
        raise BadRequest("landscape scans are limited to 14 qubits")
    sim = QAOASimulator(enc)
    res = int(min(max(int(data.get("resolution", 40)), 8), 64))
    scale = float(np.std(sim.E)) or 1.0
    gs = np.linspace(0, 2 * math.pi / scale, res)
    bs = np.linspace(0, math.pi / 2, res)
    grid = [[sim.expectation(sim.probabilities([g], [b])) for g in gs] for b in bs]
    G = np.array(grid)
    i, j = np.unravel_index(np.argmin(G), G.shape)
    return {"gammas": gs.tolist(), "betas": bs.tolist(), "values": grid, "qubits": enc.num_qubits,
            "min": {"gamma": float(gs[j]), "beta": float(bs[i]), "value": float(G[i, j])}}
