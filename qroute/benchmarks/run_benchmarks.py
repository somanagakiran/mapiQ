#!/usr/bin/env python3
"""Reproducible qroute benchmarks -> docs/benchmarks.md

    python benchmarks/run_benchmarks.py            # all tables (~10 min)
    python benchmarks/run_benchmarks.py placement  # one table

Instances are random but seeded, so every number can be regenerated.
"""
from __future__ import annotations

import statistics as st
import sys
import time
import warnings

import numpy as np

warnings.filterwarnings("ignore")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from qroute import (PlacementProblem, QAOASolver, RoutingProblem, haversine_km,  # noqa: E402
                    placement_baselines, routing_baselines, solve_qlns)

SEEDS = range(8)


def routing_instance(n, seed):
    rng = np.random.default_rng(1000 + seed)
    pts = [(17.40 + rng.normal() * 0.04, 78.47 + rng.normal() * 0.04) for _ in range(n)]
    return RoutingProblem.from_coordinates(pts, detour_factor=1.3)


def placement_instance(n_sites, k, seed, n_demand=64):
    """Demand in 8 clusters (neighbourhoods), candidate sites scattered,
    5-minute response radius: few ties, so the optimum is hard to hit."""
    rng = np.random.default_rng(2000 + seed)
    centres = rng.normal(0, 0.06, (8, 2))
    dem = np.concatenate([c + rng.normal(0, 0.02, (n_demand // 8, 2)) for c in centres])
    sites = rng.normal(0, 0.06, (n_sites, 2))
    base = np.array([17.40, 78.47])
    T = np.array([[haversine_km(*(base + d), *(base + s)) * 1.3 / 30 * 60 for s in sites] for d in dem])
    w = rng.integers(200, 6000, len(dem))
    return PlacementProblem(T, w, k=k, radius=5.0)


def fmt_pct(x):
    return f"{100 * x:.1f}%"


def routing_table():
    print("### Routing (single circuit)\n")
    print("| Stops | Encoding | Qubits | Random valid | Optimal shots (measured) | Amplification | Best sample optimal | 2-qubit gates | Time |")
    print("|---|---|---|---|---|---|---|---|---|")
    for n, enc in [(5, "compact"), (6, "compact"), (7, "compact"), (8, "compact"), (5, "onehot"), (6, "onehot")]:
        amp, rate, rnd, ok, twoq, secs = [], [], [], 0, [], []
        for s in SEEDS:
            t = time.perf_counter()
            r = QAOASolver(encoding=enc, restarts=3 if enc == "onehot" else 4).solve(routing_instance(n, s))
            secs.append(time.perf_counter() - t)
            amp.append(r.amplification); rate.append(r.optimal_rate); rnd.append(r.random_optimal_probability)
            ok += r.is_optimal; twoq.append(r.circuit_stats["compiled"]["two_qubit_gates"]); q = r.encoding["num_qubits"]
        print(f"| {n} | {enc} | {q} | {fmt_pct(st.mean(rnd))} | {fmt_pct(st.mean(rate))} | **{st.mean(amp):.1f}×** | "
              f"{ok}/{len(SEEDS)} | {int(st.mean(twoq))} | {st.mean(secs):.1f}s |")


def placement_table():
    print("\n### Placement: maximal covering location (k of n sites)\n")
    print("| Sites (qubits) | k | Valid choices | Random | Optimal shots (measured) | Amplification | QAOA best = optimum | Greedy = optimum | 2-qubit gates | Time |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for n, k in [(8, 2), (10, 3), (12, 3), (12, 4), (14, 4)]:
        amp, rate, rnd, q_ok, g_ok, fixed, misses, twoq, secs = [], [], [], 0, 0, 0, 0, [], []
        for s in SEEDS:
            p = placement_instance(n, k, s)
            base = placement_baselines(p)
            t = time.perf_counter()
            r = QAOASolver(reps=3, restarts=3).solve(p)
            secs.append(time.perf_counter() - t)
            greedy_opt = base["greedy"]["covered_weight"] >= base["exact"]["covered_weight"] - 1e-9
            q_opt = p.covered_weight(r.solution) >= base["exact"]["covered_weight"] - 1e-9
            q_ok += q_opt; g_ok += greedy_opt
            if not greedy_opt:
                misses += 1; fixed += q_opt
            amp.append(r.amplification); rate.append(r.optimal_rate); rnd.append(r.random_optimal_probability)
            twoq.append(r.circuit_stats["compiled"]["two_qubit_gates"]); vc = r.encoding["valid_solutions"]
        print(f"| {n} | {k} | {vc} | {fmt_pct(st.mean(rnd))} | {fmt_pct(st.mean(rate))} | **{st.mean(amp):.1f}×** | "
              f"{q_ok}/{len(SEEDS)} | {g_ok}/{len(SEEDS)} | {int(st.mean(twoq))} | {st.mean(secs):.1f}s |")


def noise_table():
    from qiskit_ibm_runtime import SamplerV2
    from qiskit_ibm_runtime.fake_provider import FakeTorino
    backend = FakeTorino()
    print(f"\n### Same circuits on an IBM device noise model ({backend.name}, {backend.num_qubits} qubits)\n")
    print("| Problem | Qubits | 2-qubit gates (ideal → on device) | Optimal shots ideal | Optimal shots noisy | Amplification noisy | Execution check |")
    print("|---|---|---|---|---|---|---|")
    cases = [("Route, 5 stops", routing_instance(5, 0), 2), ("Route, 6 stops", routing_instance(6, 0), 3),
             ("Placement 2 of 6", placement_instance(6, 2, 0), 2), ("Placement 3 of 8", placement_instance(8, 3, 1), 2)]
    for name, prob, reps in cases:
        ideal = QAOASolver(reps=reps).solve(prob)
        sampler = SamplerV2(mode=backend)
        sampler.options.simulator.seed_simulator = 42      # reproducible noisy sampling
        noisy = QAOASolver(reps=reps).solve(prob, sampler=sampler)
        print(f"| {name} | {ideal.encoding['num_qubits']} | {ideal.circuit_stats['compiled']['two_qubit_gates']} → "
              f"{noisy.circuit_stats['compiled']['two_qubit_gates']} | {fmt_pct(ideal.optimal_rate)} | {fmt_pct(noisy.optimal_rate)} | "
              f"{noisy.amplification:.1f}× | {'pass' if noisy.execution_check['consistent'] else 'noise detected (z = %.1f)' % noisy.execution_check['z_score']} |")


def qlns_table():
    print("\n### Q-LNS on larger routes (km, lower is better)\n")
    print("| Stops | Greedy | 2-opt | Exact | Q-LNS (QAOA moves only) | Q-LNS + 2-opt | QAOA circuits | Max qubits |")
    print("|---|---|---|---|---|---|---|---|")
    solver = QAOASolver(restarts=2, maxiter=150, shots=1024)
    for n in (10, 12, 14):
        for s in range(2):
            p = routing_instance(n, s)
            b = routing_baselines(p)
            pure = solve_qlns(p, solver, classical_moves=False)
            both = solve_qlns(p, solver, classical_moves=True)
            print(f"| {n} | {b['greedy']['cost']:.2f} | {b['2opt']['cost']:.2f} | {b['exact']['cost']:.2f} | "
                  f"{pure.cost:.2f} | {both.cost:.2f} | {pure.qaoa_calls + both.qaoa_calls} | {max(pure.max_qubits, both.max_qubits)} |")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    tables = {"routing": routing_table, "placement": placement_table, "noise": noise_table, "qlns": qlns_table}
    for name, fn in tables.items():
        if which in ("all", name):
            fn()
