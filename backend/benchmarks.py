#!/usr/bin/env python3
"""Reproducible benchmark: QAOA vs random guessing vs classical.

    python backend/benchmarks.py            # prints Markdown tables

Random city-scale instances (fixed seeds), open paths with fixed endpoints.
"""
from __future__ import annotations

import statistics as st
import sys
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
warnings.filterwarnings("ignore")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from quantum_engine.classical import benchmark                    # noqa: E402
from quantum_engine.devices import get_device                     # noqa: E402
from quantum_engine.hybrid import solve_hybrid                    # noqa: E402
from quantum_engine.problem import RoutingProblem, haversine_matrix  # noqa: E402
from quantum_engine.qaoa import QAOAConfig, solve_qaoa            # noqa: E402

SEEDS = range(5)


def instance(n, seed, round_trip=False):
    rng = np.random.default_rng(1000 + seed)
    pts = [{"lat": 17.40 + rng.normal() * 0.04, "lng": 78.47 + rng.normal() * 0.04} for _ in range(n)]
    return RoutingProblem(haversine_matrix(pts, 1.3), start=0, round_trip=round_trip)


def qaoa_table():
    rows = []
    cases = [(5, "compact", "aer"), (6, "compact", "aer"), (7, "compact", "aer"), (8, "compact", "aer"),
             (6, "compact", "noisy"), (5, "onehot", "aer"), (6, "onehot", "aer")]
    for n, enc, dev in cases:
        device = get_device(dev)
        p_opt, sampled, base, amp, hit, secs, qubits, twoq = [], [], [], [], [], [], 0, []
        for s in SEEDS:
            prob = instance(n, s)
            t = time.perf_counter()
            r = solve_qaoa(prob, QAOAConfig(encoding=enc, restarts=3 if enc == "onehot" else 4), device)
            secs.append(time.perf_counter() - t)
            qubits = r["num_qubits"]
            p_opt.append(r["ideal"]["optimal_probability"])
            sampled.append(r["optimal_rate"])
            base.append(r["baseline"]["optimal_probability"])
            amp.append(r["amplification"])
            hit.append(r["cost_km"] is not None and r["cost_km"] <= r["optimal_cost_km"] + 1e-9)
            twoq.append(r["circuit"]["compiled"]["two_qubit_gates"])
        rows.append(f"| {n} | {enc} | {qubits} | {dev} | {st.mean(base):.1%} | {st.mean(p_opt):.1%} | "
                    f"{st.mean(sampled):.1%} | **{st.mean(amp):.1f}×** | {sum(hit)}/{len(hit)} | "
                    f"{int(st.mean(twoq))} | {st.mean(secs):.1f}s |")
    print("| Stops | Encoding | Qubits | Device | Random valid route | QAOA P(opt) ideal | "
          "Optimal shots | Amplification | Found optimum | 2q gates | Time |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    print("\n".join(rows))


def hybrid_table():
    print("\n| Stops | Greedy | 2-opt | Exact | Pure Q-LNS | Q-LNS gain | Hybrid (2-opt + QAOA) | Circuits | Time |")
    print("|---|---|---|---|---|---|---|---|---|")
    device = get_device("aer")
    cfg = QAOAConfig(restarts=2, maxiter=150, shots=1024)
    for n in (10, 12, 14):
        for s in range(2):
            prob = instance(n, s)
            b = benchmark(prob)
            t = time.perf_counter()
            pure = solve_hybrid(prob, cfg, device, classical_moves=False)
            both = solve_hybrid(prob, cfg, device, classical_moves=True)
            secs = time.perf_counter() - t
            ex = b.get("exact", {}).get("cost_km")
            print(f"| {n} | {b['greedy']['cost_km']:.2f} | {b['2opt']['cost_km']:.2f} | {ex:.2f} | "
                  f"{pure['cost_km']:.2f} | −{pure['gain']['quantum_km']:.2f} km | {both['cost_km']:.2f} | "
                  f"{pure['qaoa_calls'] + both['qaoa_calls']} | {secs:.0f}s |")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "qaoa"):
        qaoa_table()
    if which in ("all", "hybrid"):
        hybrid_table()
