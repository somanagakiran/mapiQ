"""QAOA for routing: fast variational loop + real Qiskit circuits.

Pipeline
--------
1. An ``Encoding`` maps routes to basis states and gives the diagonal cost
   vector ``E`` (energy of every basis state).
2. The variational loop runs on a vectorised NumPy statevector simulator:
   the cost layer ``exp(-i*gamma*H_C)`` is diagonal, so it's one element-wise
   phase multiply; mixers are batched 1-/2-qubit rotations.  That's orders of
   magnitude faster than re-simulating circuits, which buys multi-start
   COBYLA, CVaR objectives and full energy-landscape scans.
3. The optimised angles are bound into a genuine Qiskit ``QuantumCircuit``,
   compiled with the preset pass manager and executed through a **SamplerV2**
   primitive on the chosen device (ideal Aer, noisy IBM device model, or a
   real IBM Quantum processor).
4. Shots are decoded into routes.  We report the probability of sampling the
   true optimum, amplification over random guessing, and a statistical check
   that the executed circuit reproduces the optimised state.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
from scipy.optimize import minimize

from .encodings import Encoding, make_encoding
from .problem import RoutingProblem


# =========================================================== fast simulator
class FastQAOASimulator:
    def __init__(self, enc: Encoding):
        self.enc = enc
        self.n = enc.num_qubits
        self.E = enc.E
        self.mixer = enc.mixer
        self.pairs = enc.xy_pairs()
        self.psi0 = enc.initial_state()
        self.order = np.argsort(self.E, kind="stable")
        self.E_sorted = self.E[self.order]

    def _rx_all(self, psi, beta):
        c, s = math.cos(beta), -1j * math.sin(beta)
        for qb in range(self.n):
            v = psi.reshape(-1, 2, 1 << qb)
            a0 = v[:, 0, :].copy()
            a1 = v[:, 1, :]
            v[:, 0, :] = c * a0 + s * a1
            v[:, 1, :] = s * a0 + c * a1
        return psi

    def _xy(self, psi, beta):
        c, s = math.cos(beta), -1j * math.sin(beta)
        for a, b in self.pairs:
            lo, hi = min(a, b), max(a, b)
            v = psi.reshape(-1, 2, 1 << (hi - lo - 1), 2, 1 << lo)
            s01 = v[:, 0, :, 1, :].copy()
            s10 = v[:, 1, :, 0, :].copy()
            v[:, 0, :, 1, :] = c * s01 + s * s10
            v[:, 1, :, 0, :] = s * s01 + c * s10
        return psi

    def statevector(self, gammas, betas):
        psi = self.psi0.copy()
        for g, b in zip(gammas, betas):
            psi *= np.exp(-1j * g * self.E)
            psi = self._rx_all(psi, b) if self.mixer == "x" else self._xy(psi, b)
        return psi

    def probabilities(self, gammas, betas):
        p = np.abs(self.statevector(gammas, betas)) ** 2
        return p / p.sum()

    def expectation(self, probs) -> float:
        return float(probs @ self.E)

    def cvar(self, probs, alpha: float) -> float:
        """Conditional value at risk: mean energy of the best ``alpha`` mass."""
        ps = probs[self.order]
        cum = np.cumsum(ps)
        idx = min(int(np.searchsorted(cum, alpha)), len(ps) - 1)
        before = cum[idx - 1] if idx > 0 else 0.0
        return (float(ps[:idx] @ self.E_sorted[:idx]) + (alpha - before) * self.E_sorted[idx]) / alpha


# =========================================================== configuration
@dataclass
class QAOAConfig:
    encoding: str = "compact"     # "compact" | "onehot"
    mixer: str = "xy"             # one-hot only: "xy" | "x"
    reps: int = 3
    objective: str = "cvar"       # "cvar" | "expectation"
    cvar_alpha: float = 0.25
    maxiter: int = 200
    restarts: int = 4
    shots: int = 2048
    penalty_factor: float = 2.0
    seed: int = 7

    def validate(self):
        if self.encoding not in ("compact", "onehot"):
            raise ValueError("encoding must be 'compact' or 'onehot'")
        if self.mixer not in ("x", "xy"):
            raise ValueError("mixer must be 'x' or 'xy'")
        if self.objective not in ("expectation", "cvar"):
            raise ValueError("objective must be 'expectation' or 'cvar'")
        if not 0 < float(self.cvar_alpha) <= 1:
            raise ValueError("cvar_alpha must be in (0, 1]")
        self.reps = int(min(max(int(self.reps), 1), 8))
        self.shots = int(min(max(int(self.shots), 64), 100_000))
        self.maxiter = int(min(max(int(self.maxiter), 10), 2000))
        self.restarts = int(min(max(int(self.restarts), 1), 12))
        self.penalty_factor = float(min(max(float(self.penalty_factor), 0.5), 20.0))
        return self


def encode(problem: RoutingProblem, cfg: QAOAConfig) -> Encoding:
    return make_encoding(problem, cfg.encoding, cfg.mixer, cfg.penalty_factor)


# =========================================================== optimisation
def optimise_parameters(sim: FastQAOASimulator, cfg: QAOAConfig,
                        progress: Optional[Callable[[dict], None]] = None) -> dict:
    rng = np.random.default_rng(cfg.seed)
    p = cfg.reps
    history: list = []
    best = {"value": float("inf"), "x": None}

    def objective(x):
        probs = sim.probabilities(x[:p], x[p:])
        val = sim.cvar(probs, cfg.cvar_alpha) if cfg.objective == "cvar" else sim.expectation(probs)
        history.append(val)
        if val < best["value"]:
            best["value"], best["x"] = val, x.copy()
        if progress and len(history) % 10 == 0:
            progress({"stage": "optimising", "evaluations": len(history),
                      "energy": val, "best_energy": best["value"], "history": history[-300:]})
        return val

    # Start 1: linear ramp (discretised annealing schedule). Others: random.
    dt = 0.8
    starts = [np.concatenate([np.linspace(dt / p, dt, p), np.linspace(dt, dt / p, p)])]
    gmax = 2 * math.pi if sim.enc.name == "compact" else math.pi
    for _ in range(cfg.restarts - 1):
        starts.append(np.concatenate([rng.uniform(0, gmax, p), rng.uniform(0, math.pi / 2, p)]))

    runs = []
    for x0 in starts:
        res = minimize(objective, x0, method="COBYLA",
                       options={"maxiter": cfg.maxiter, "rhobeg": 0.5})
        runs.append({"value": float(res.fun), "nfev": int(res.nfev)})
    x = best["x"]
    return {"gammas": x[:p].tolist(), "betas": x[p:].tolist(),
            "objective_value": float(best["value"]), "history": history, "runs": runs}


def energy_landscape(sim: FastQAOASimulator, resolution: int = 40) -> dict:
    """<H_C> over a (gamma, beta) grid for a single QAOA layer."""
    resolution = int(min(max(resolution, 8), 80))
    gmax = 2 * math.pi if sim.enc.name == "compact" else math.pi
    gs = np.linspace(0, gmax, resolution)
    bs = np.linspace(0, math.pi / 2, resolution)
    grid = np.empty((resolution, resolution))
    for i, b in enumerate(bs):
        for j, g in enumerate(gs):
            grid[i, j] = sim.expectation(sim.probabilities([g], [b]))
    i, j = np.unravel_index(np.argmin(grid), grid.shape)
    return {"gammas": gs.tolist(), "betas": bs.tolist(), "values": grid.tolist(),
            "min": {"gamma": float(gs[j]), "beta": float(bs[i]), "value": float(grid[i, j])}}


# =========================================================== qiskit circuit
def build_circuit(enc: Encoding, gammas, betas, measure: bool = True):
    """The QAOA circuit, with angles bound, as a Qiskit QuantumCircuit."""
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import XXPlusYYGate

    n = enc.num_qubits
    qc = QuantumCircuit(n, name=f"QAOA[{enc.name}]")
    enc.apply_initial(qc)
    pairs = enc.xy_pairs()
    for g, b in zip(gammas, betas):
        qc.barrier()
        enc.apply_cost(qc, g)
        if enc.mixer == "x":
            qc.rx(2 * b, range(n))
        else:
            for a, c in pairs:
                qc.append(XXPlusYYGate(2 * b), [a, c])
    if measure:
        qc.measure_all()
    return qc


def circuit_stats(circ) -> dict:
    ops = {k: int(v) for k, v in circ.count_ops().items()}
    two_q = sum(1 for inst in circ.data
                if inst.operation.num_qubits == 2 and inst.operation.name != "barrier")
    active = {circ.find_bit(q).index for inst in circ.data
              if inst.operation.name not in ("barrier",) for q in inst.qubits}
    return {"depth": int(circ.depth()), "size": int(circ.size()), "ops": ops,
            "two_qubit_gates": int(two_q), "width": int(circ.num_qubits),
            "active_qubits": len(active)}


def draw_circuit(enc: Encoding, reps: int) -> Optional[str]:
    """Readable text diagram of one QAOA layer (high-level gates)."""
    try:
        circ = build_circuit(enc, [0.5] * min(reps, 1), [0.5] * min(reps, 1), measure=False)
        return str(circ.draw(output="text", fold=-1, idle_wires=False))
    except Exception:
        return None


# =========================================================== result analysis
def analyse_counts(enc: Encoding, counts: dict, optimal_cost: float) -> dict:
    prob = enc.problem
    total = sum(counts.values()) or 1
    feasible = optimal = 0
    best_route, best_cost = None, float("inf")
    rows = []
    route_hist: dict = {}
    for state, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        route = enc.decode(state)
        cost = prob.route_cost(route) if route else None
        if route:
            feasible += c
            key = tuple(route)
            route_hist[key] = route_hist.get(key, 0) + c
            if cost < best_cost - 1e-12:
                best_route, best_cost = route, cost
            if cost <= optimal_cost + 1e-9:
                optimal += c
        if len(rows) < 16:
            rows.append({"bitstring": format(state, f"0{enc.num_qubits}b"),
                         "probability": c / total, "feasible": route is not None,
                         "route": route, "cost_km": cost,
                         "optimal": bool(cost is not None and cost <= optimal_cost + 1e-9)})
    source = "best_sampled"
    marginal = enc.marginal_decode(counts)
    if marginal is not None:
        mc = prob.route_cost(marginal)
        if best_route is None or mc < best_cost - 1e-12:
            source = "marginal_decoding"
            best_route, best_cost = marginal, mc
    top_routes = sorted(route_hist.items(), key=lambda kv: -kv[1])[:10]
    return {
        "route": [int(x) for x in best_route] if best_route else None,
        "cost_km": best_cost if best_route else None,
        "route_source": source,
        "feasible_rate": feasible / total,
        "optimal_rate": optimal / total,
        "distinct_outcomes": len(counts),
        "top_measurements": rows,
        "top_routes": [{"route": list(r), "cost_km": prob.route_cost(r), "probability": c / total,
                        "optimal": prob.route_cost(r) <= optimal_cost + 1e-9} for r, c in top_routes],
    }


# =========================================================== top-level solve
def solve_qaoa(problem: RoutingProblem, cfg: QAOAConfig, device=None,
               progress: Optional[Callable[[dict], None]] = None,
               optimal_cost: Optional[float] = None) -> dict:
    """Optimise angles on the fast simulator, then execute on ``device``."""
    from .devices import get_device

    cfg.validate()
    t0 = time.perf_counter()
    device = device or get_device("aer")
    emit = progress or (lambda _: None)

    enc = encode(problem, cfg)
    emit({"stage": "encoding", "qubits": enc.num_qubits, "encoding": enc.name})
    sim = FastQAOASimulator(enc)
    params = optimise_parameters(sim, cfg, emit)
    t_opt = time.perf_counter()

    # Ideal final state -> exact success probabilities.
    probs = sim.probabilities(params["gammas"], params["betas"])
    opt_c = optimal_cost if optimal_cost is not None else enc.best_valid_cost()
    opt_states = enc.optimal_states(opt_c)
    valid_states = enc.valid_states()
    p_opt = float(probs[opt_states].sum())
    p_valid = float(probs[valid_states].sum())
    n_opt_routes = len({tuple(enc.decode(int(s))) for s in opt_states})
    baseline = n_opt_routes / math.factorial(enc.k)   # random valid route

    emit({"stage": "compiling", "device": device.name})
    circ = build_circuit(enc, params["gammas"], params["betas"])
    logical = circuit_stats(circ.decompose(reps=3))
    isa = device.compile(circ)
    compiled = circuit_stats(isa)

    emit({"stage": "executing", "device": device.name, "shots": cfg.shots})
    exec_info = device.run(isa, cfg.shots, num_qubits=enc.num_qubits)
    counts = exec_info["counts"]
    t_run = time.perf_counter()

    analysis = analyse_counts(enc, counts, opt_c)

    # Self-check: does the executed circuit reproduce the optimised state?
    # Compare sampled mean energy with the exact expectation (z-score).
    states = np.fromiter(counts.keys(), dtype=np.int64)
    weights = np.fromiter(counts.values(), dtype=float)
    shots_total = float(weights.sum())
    mean_ideal = sim.expectation(probs)
    mean_s = float(weights @ sim.E[states] / shots_total)
    var = float(probs @ (sim.E - mean_ideal) ** 2)
    stderr = math.sqrt(var / shots_total) if shots_total else float("nan")
    z = abs(mean_s - mean_ideal) / stderr if stderr > 0 else 0.0
    check = {"ideal_energy": mean_ideal, "sampled_energy": mean_s, "std_error": stderr,
             "z_score": z, "consistent": bool(z < 4.0)}

    qasm = None
    try:
        from qiskit import qasm3
        qasm = qasm3.dumps(isa)
        if len(qasm) > 400_000:
            qasm = None
    except Exception:
        qasm = None

    return {
        **analysis,
        "solver": "qaoa",
        "encoding": enc.describe(),
        "device": exec_info["device"],
        "config": dict(cfg.__dict__),
        "num_qubits": enc.num_qubits,
        "parameters": {"gammas": params["gammas"], "betas": params["betas"]},
        "objective_value": params["objective_value"],
        "convergence": params["history"],
        "restarts": params["runs"],
        "ideal": {"optimal_probability": p_opt, "valid_probability": p_valid,
                  "expected_energy": mean_ideal, "min_energy": float(sim.E.min())},
        "baseline": {"optimal_probability": baseline, "label": "random valid route"},
        # measured on the device (includes noise) vs the ideal optimised state
        "amplification": analysis["optimal_rate"] / baseline if baseline > 0 else None,
        "ideal_amplification": p_opt / baseline if baseline > 0 else None,
        "execution_check": check,
        "optimal_cost_km": opt_c,
        "approximation_ratio": (opt_c / analysis["cost_km"]) if analysis["cost_km"] else None,
        "circuit": {"logical": logical, "compiled": compiled, "qasm3": qasm,
                    "diagram": draw_circuit(enc, cfg.reps) if enc.num_qubits <= 16 else None},
        "timing_ms": {"optimise": (t_opt - t0) * 1000, "execute": (t_run - t_opt) * 1000,
                      "total": (time.perf_counter() - t0) * 1000},
    }
