"""QAOASolver: train angles, build the circuit, run it on any SamplerV2.

    from qiskit_aer.primitives import SamplerV2
    result = QAOASolver(reps=3).solve(problem, sampler=SamplerV2())

On IBM hardware pass a Qiskit Runtime ``SamplerV2(mode=backend)``; the
circuit is transpiled for that backend's target automatically (or pass your
own ``pass_manager``).
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, fields
from typing import Callable, Optional

import numpy as np
from scipy.optimize import minimize

from .encodings import Encoding, encode
from .simulator import QAOASimulator


@dataclass
class QAOAResult:
    solution: object                 # best route (list) or site set (list)
    objective: float                 # true objective of ``solution`` (minimised)
    optimal_objective: float         # exact optimum over all valid solutions
    is_optimal: bool
    counts: dict                     # {basis state int: shots}
    shots: int
    valid_rate: float                # share of shots that decode to a valid solution
    optimal_rate: float              # share of shots that are optimal (measured)
    ideal_optimal_probability: float  # same, for the noise-free trained state
    random_optimal_probability: float  # picking one valid solution uniformly at random
    amplification: float             # optimal_rate / random_optimal_probability
    ideal_amplification: float
    parameters: dict                 # {"gammas": [...], "betas": [...]}
    history: list                    # objective per evaluation during training
    execution_check: dict            # z-test of sampled vs ideal energy
    circuit_stats: dict
    encoding: dict
    top_solutions: list
    backend: Optional[str] = None
    job_id: Optional[str] = None
    timing_ms: dict = field(default_factory=dict)
    physical_qubits: list = field(default_factory=list)   # device qubits used, by logical index
    isa_circuit: object = field(default=None, repr=False, compare=False)  # compiled circuit

    def to_dict(self) -> dict:
        """JSON-friendly dict (the compiled circuit is omitted; see ``qasm()``)."""
        d = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "isa_circuit"}
        d["counts"] = {int(k): int(v) for k, v in self.counts.items()}
        return d

    def qasm(self) -> Optional[str]:
        """The executed circuit as OpenQASM 3."""
        if self.isa_circuit is None:
            return None
        from qiskit import qasm3
        return qasm3.dumps(self.isa_circuit)


def _isa_pass_manager(sampler, seed=None):
    """Preset pass manager for the sampler's backend, if it has one."""
    from qiskit.transpiler import generate_preset_pass_manager
    backend = getattr(sampler, "mode", None) or getattr(sampler, "_backend", None)
    # A plain AerSimulator (no coupling map) accepts any gate natively, which
    # would hide the real cost; compile to a hardware basis instead.
    generic_sim = (type(backend).__name__ == "AerSimulator"
                   and getattr(backend.configuration(), "coupling_map", None) is None) if backend is not None else True
    if backend is not None and hasattr(backend, "target") and not generic_sim:
        return generate_preset_pass_manager(optimization_level=3, backend=backend,
                                            seed_transpiler=seed), backend
    return generate_preset_pass_manager(optimization_level=2, basis_gates=["rz", "sx", "x", "cx"],
                                        seed_transpiler=seed), None


def _physical_qubits(isa, n: int) -> list:
    """Device qubit used for each logical qubit (empty if no layout)."""
    layout = getattr(isa, "layout", None)
    if layout is None:
        return []
    try:
        return [int(q) for q in layout.final_index_layout()[:n]]
    except Exception:
        return []


def circuit_stats(circ) -> dict:
    ops = {k: int(v) for k, v in circ.count_ops().items()}
    twoq = sum(1 for ins in circ.data if ins.operation.num_qubits == 2
               and ins.operation.name != "barrier")
    active = {circ.find_bit(q).index for ins in circ.data
              if ins.operation.name != "barrier" for q in ins.qubits}
    return {"depth": int(circ.depth()), "size": int(circ.size()), "two_qubit_gates": int(twoq),
            "width": int(circ.num_qubits), "active_qubits": len(active), "ops": ops}


class QAOASolver:
    """QAOA with CVaR training on a fast simulator and execution on SamplerV2.

    Parameters
    ----------
    reps : QAOA depth p.
    objective : ``"cvar"`` (default, Barkoutsos et al. 2020) or ``"expectation"``.
    cvar_alpha : tail fraction for CVaR.
    restarts, maxiter : multi-start COBYLA budget.
    shots : shots for the final sampling run.
    encoding : routing only -- ``"compact"`` or ``"onehot"``.
    encoding_options : forwarded to the encoding (e.g. ``max_terms``,
        ``penalty``, ``mixer``, ``cost``).
    seed : RNG seed for restarts.
    cost_gate : ``"auto"`` (compile both cost-layer implementations and keep
        the one with fewer two-qubit gates on the target), ``"pauli"`` or
        ``"diagonal"``.
    """

    def __init__(self, reps: int = 3, objective: str = "cvar", cvar_alpha: float = 0.25,
                 restarts: int = 4, maxiter: int = 200, shots: int = 2048,
                 encoding: str = "auto", encoding_options: Optional[dict] = None, seed: int = 7,
                 cost_gate: str = "auto"):
        if objective not in ("cvar", "expectation"):
            raise ValueError("objective must be 'cvar' or 'expectation'")
        if not 0 < cvar_alpha <= 1:
            raise ValueError("cvar_alpha must be in (0, 1]")
        self.reps = int(reps)
        self.objective = objective
        self.cvar_alpha = float(cvar_alpha)
        self.restarts = int(restarts)
        self.maxiter = int(maxiter)
        self.shots = int(shots)
        self.encoding = encoding
        self.encoding_options = dict(encoding_options or {})
        self.seed = seed
        if cost_gate not in ("auto", "pauli", "diagonal"):
            raise ValueError("cost_gate must be 'auto', 'pauli' or 'diagonal'")
        self.cost_gate = cost_gate

    # ------------------------------------------------------------ pieces
    def encode(self, problem) -> Encoding:
        return encode(problem, self.encoding, **self.encoding_options)

    def ansatz(self, enc: Encoding, measure: bool = True):
        """Parameterised QAOA circuit with ParameterVectors ``γ`` and ``β``."""
        from qiskit.circuit import ParameterVector
        from qiskit.circuit.library import PauliEvolutionGate
        gammas, betas = ParameterVector("γ", self.reps), ParameterVector("β", self.reps)
        qc = enc.initial_circuit().copy()
        qc.name = f"QAOA[{enc.name}, p={self.reps}]"
        for g, b in zip(gammas, betas):
            qc.barrier()
            qc.append(PauliEvolutionGate(enc.hamiltonian, time=g, label="U_C(γ)"), range(enc.num_qubits))
            enc.apply_mixer(qc, b)
        if measure:
            qc.measure_all()
        return qc

    def bound_circuit(self, enc: Encoding, gammas, betas, cost_gate: str = "pauli"):
        """QAOA circuit with numeric angles.

        ``cost_gate='pauli'``    -> PauliEvolutionGate of the cost Hamiltonian;
        ``cost_gate='diagonal'`` -> one DiagonalGate exp(-i*gamma*diag(H)).
        Both implement exactly the same unitary (up to global phase); which is
        cheaper after transpilation depends on the Hamiltonian's structure.
        """
        if cost_gate == "pauli":
            return self.bind(self.ansatz(enc), gammas, betas)
        from qiskit.circuit.library import DiagonalGate
        qc = enc.initial_circuit().copy()
        qc.name = f"QAOA[{enc.name}, p={self.reps}]"
        for g, b in zip(gammas, betas):
            qc.barrier()
            qc.append(DiagonalGate(np.exp(-1j * g * enc.train_diagonal).tolist()), range(enc.num_qubits))
            enc.apply_mixer(qc, b)
        qc.measure_all()
        return qc

    @staticmethod
    def bind(circuit, gammas, betas):
        """Bind angles by name.  (A plain list would be matched to parameters in
        sorted order, where 'β' comes before 'γ'.)"""
        values = {}
        for p in circuit.parameters:
            vec, idx = p.vector.name, p.index
            values[p] = gammas[idx] if vec == "γ" else betas[idx]
        return circuit.assign_parameters(values)

    def train(self, enc: Encoding, progress: Optional[Callable] = None) -> dict:
        sim = QAOASimulator(enc)
        p = self.reps
        rng = np.random.default_rng(self.seed)
        history: list = []
        best = {"value": math.inf, "x": None}

        # Optimise u = (gamma * sigma_E, beta) so both angles live on the same
        # scale whatever the units of the cost operator are.
        scale = float(np.std(sim.E)) or 1.0

        def f(u):
            probs = sim.probabilities(u[:p] / scale, u[p:])
            v = sim.cvar(probs, self.cvar_alpha) if self.objective == "cvar" else sim.expectation(probs)
            history.append(v)
            if v < best["value"]:
                best["value"], best["x"] = v, u.copy()
            if progress and len(history) % 10 == 0:
                progress({"stage": "training", "evaluations": len(history),
                          "best": best["value"], "history": history[-300:]})
            return v

        # start 1: linear ramp (discretised annealing); others: random
        starts = [np.concatenate([np.linspace(0.8 / p, 0.8, p), np.linspace(0.8, 0.8 / p, p)])]
        for _ in range(self.restarts - 1):
            starts.append(np.concatenate([rng.uniform(0, 2 * math.pi, p), rng.uniform(0, math.pi / 2, p)]))
        runs = []
        for u0 in starts:
            r = minimize(f, u0, method="COBYLA", options={"maxiter": self.maxiter, "rhobeg": 0.5})
            runs.append({"value": float(r.fun), "evaluations": int(r.nfev)})
        u = best["x"]

        # Refinement: CVaR is satisfied as soon as the best answers hold an
        # alpha share of the probability, so it can stop early (e.g. at 25%).
        # Continue on the full expectation from there, and accept the result
        # only if the CVaR tail is no worse.
        if self.objective == "cvar":
            cvar_best = best["value"]

            def g(v):
                probs = sim.probabilities(v[:p] / scale, v[p:])
                e = sim.expectation(probs)
                history.append(sim.cvar(probs, self.cvar_alpha))
                return e
            r2 = minimize(g, u, method="COBYLA", options={"maxiter": max(30, self.maxiter // 2), "rhobeg": 0.2})
            probs2 = sim.probabilities(r2.x[:p] / scale, r2.x[p:])
            if sim.cvar(probs2, self.cvar_alpha) <= cvar_best + 1e-9:
                u = r2.x
            runs.append({"value": float(sim.cvar(probs2, self.cvar_alpha)), "evaluations": int(r2.nfev), "stage": "refine"})
        return {"gammas": (u[:p] / scale).tolist(), "betas": u[p:].tolist(),
                "value": float(best["value"]), "history": history, "runs": runs, "simulator": sim}

    # ------------------------------------------------------------ solve
    def solve(self, problem, sampler=None, pass_manager=None,
              progress: Optional[Callable] = None) -> QAOAResult:
        emit = progress or (lambda _: None)
        t0 = time.perf_counter()
        enc = self.encode(problem)
        emit({"stage": "encoded", "qubits": enc.num_qubits, "encoding": enc.name})
        trained = self.train(enc, emit)
        sim: QAOASimulator = trained.pop("simulator")
        t_train = time.perf_counter()

        # exact optimum & ideal success probability
        probs = sim.probabilities(trained["gammas"], trained["betas"])
        valid = list(enc.valid_states())
        objs = np.array([enc.objective(s) for _, s in valid])
        opt = float(objs.min())
        is_opt = objs <= opt + 1e-9 * max(1.0, abs(opt))
        opt_states = np.array([st for (st, _), o in zip(valid, is_opt) if o], dtype=np.int64)
        valid_states = np.array([st for st, _ in valid], dtype=np.int64)
        distinct_opt = {tuple(s) for (_, s), o in zip(valid, is_opt) if o}
        distinct_all = {tuple(s) for _, s in valid}
        random_p = len(distinct_opt) / len(distinct_all)
        ideal_p = float(probs[opt_states].sum())

        # execute
        if sampler is None:
            from qiskit_aer.primitives import SamplerV2
            sampler = SamplerV2(seed=self.seed)
        pm, backend = (pass_manager, None) if pass_manager is not None else _isa_pass_manager(sampler, self.seed)
        emit({"stage": "transpiling", "backend": getattr(backend, "name", "aer")})
        variants = [self.cost_gate] if self.cost_gate != "auto" else (
            ["pauli", "diagonal"] if enc.num_qubits <= 10 else ["pauli"])
        best_isa = None
        for v in variants:
            c = self.bound_circuit(enc, trained["gammas"], trained["betas"], v)
            isa_v = pm.run(c)
            twoq = circuit_stats(isa_v)["two_qubit_gates"]
            if best_isa is None or twoq < best_isa[2]:
                best_isa = (c, isa_v, twoq, v)
        circ, isa, _, chosen_gate = best_isa
        logical = circuit_stats(circ.decompose(reps=3))
        compiled = circuit_stats(isa)
        compiled["cost_gate"] = chosen_gate
        emit({"stage": "executing", "backend": getattr(backend, "name", "aer"), "shots": self.shots})
        job = sampler.run([isa], shots=self.shots)
        job_id = None
        try:
            job_id = job.job_id()
        except Exception:
            pass
        if job_id:
            emit({"stage": "queued", "job_id": job_id})
        pub = job.result()[0]
        counts = {int(k): int(v) for k, v in pub.data.meas.get_int_counts().items()}
        t_run = time.perf_counter()

        # analyse samples with the TRUE objective
        total = sum(counts.values()) or 1
        n_valid = n_opt = 0
        best_sol, best_obj = None, math.inf
        agg: dict = {}
        for st, c in counts.items():
            sol = enc.decode(st)
            if sol is None:
                continue
            o = enc.objective(sol)
            n_valid += c
            key = tuple(sol)
            agg[key] = agg.get(key, 0) + c
            if o <= opt + 1e-9 * max(1.0, abs(opt)):
                n_opt += c
            if o < best_obj - 1e-12:
                best_sol, best_obj = sol, o
        if hasattr(enc, "marginal_decode"):
            md = enc.marginal_decode(counts)
            if md is not None and enc.objective(md) < best_obj - 1e-12:
                best_sol, best_obj = md, enc.objective(md)
        top = sorted(agg.items(), key=lambda kv: -kv[1])[:12]

        # execution check: sampled mean of the trained diagonal vs exact
        states = np.fromiter(counts.keys(), dtype=np.int64)
        w = np.fromiter(counts.values(), dtype=float)
        mean_ideal = sim.expectation(probs)
        mean_sampled = float(w @ sim.E[states] / w.sum())
        se = math.sqrt(float(probs @ (sim.E - mean_ideal) ** 2) / w.sum())
        z = abs(mean_sampled - mean_ideal) / se if se > 0 else 0.0

        optimal_rate = n_opt / total
        return QAOAResult(
            solution=[int(x) for x in best_sol] if best_sol is not None else None,
            objective=best_obj if best_sol is not None else math.inf,
            optimal_objective=opt,
            is_optimal=best_sol is not None and best_obj <= opt + 1e-9 * max(1.0, abs(opt)),
            counts=counts, shots=total, valid_rate=n_valid / total, optimal_rate=optimal_rate,
            ideal_optimal_probability=ideal_p, random_optimal_probability=random_p,
            amplification=optimal_rate / random_p, ideal_amplification=ideal_p / random_p,
            parameters={"gammas": trained["gammas"], "betas": trained["betas"]},
            history=trained["history"],
            execution_check={"ideal_energy": mean_ideal, "sampled_energy": mean_sampled,
                             "std_error": se, "z_score": z, "consistent": bool(z < 4.0)},
            circuit_stats={"logical": logical, "compiled": compiled},
            encoding=enc.describe(),
            top_solutions=[{"solution": list(s), "probability": c / total,
                            "objective": enc.objective(list(s)),
                            "optimal": enc.objective(list(s)) <= opt + 1e-9 * max(1.0, abs(opt))}
                           for s, c in top],
            backend=getattr(backend, "name", None) or "aer_simulator",
            job_id=job_id,
            physical_qubits=_physical_qubits(isa, enc.num_qubits),
            isa_circuit=isa,
            timing_ms={"train": (t_train - t0) * 1e3, "execute": (t_run - t_train) * 1e3,
                       "total": (time.perf_counter() - t0) * 1e3},
        )
