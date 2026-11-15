"""Generate and execute the tutorial notebooks (outputs are real runs).

    python docs/tutorials/build_notebooks.py
"""
from pathlib import Path

import nbformat as nbf
from nbclient import NotebookClient

HERE = Path(__file__).parent


def md(s):
    return nbf.v4.new_markdown_cell(s.strip())


def code(s):
    return nbf.v4.new_code_cell(s.strip())


SETUP = code("""
import warnings; warnings.filterwarnings("ignore")
import numpy as np
import matplotlib.pyplot as plt
import qiskit, qroute
print("qiskit", qiskit.__version__, "| qroute", qroute.__version__)
""")

routing = [
    md("""
# 1 · Routing with QAOA

Six landmarks in Hyderabad. The tour starts at Charminar and ends at HITEC City, so **4 stops** have to be put in order: 4! = 24 possible routes.

This notebook covers:
1. building the problem and the exact classical answer,
2. the **compact (Lehmer) encoding**: 24 routes in 5 qubits, every shot valid,
3. training QAOA and running the circuit through a Qiskit `SamplerV2`,
4. comparing with the textbook **one-hot** encoding.
"""),
    SETUP,
    code("""
from qroute import RoutingProblem, QAOASolver, CompactRouting, OneHotRouting, routing_baselines

places = {"Charminar": (17.3616, 78.4747), "Salar Jung Museum": (17.3713, 78.4804),
          "Golconda Fort": (17.3833, 78.4011), "Birla Mandir": (17.4062, 78.4691),
          "Hussain Sagar": (17.4239, 78.4738), "HITEC City": (17.4435, 78.3772)}
problem = RoutingProblem.from_coordinates(list(places.values()), detour_factor=1.3, names=list(places))
for name, b in routing_baselines(problem).items():
    print(f"{name:7s} {b['cost']:6.2f} km  ", " → ".join(problem.names[i] for i in b["route"]))
"""),
    md("""
## The compact encoding

Each basis state |s⟩ is the **Lehmer code** (the index in the factorial number system) of one ordering. 24 orderings need ⌈log₂ 24⌉ = 5 qubits; the 8 spare states repeat valid routes, so *every* measurement is a valid route.

The cost of every route goes into a diagonal operator. A Walsh–Hadamard transform rewrites it as a sum of Pauli-Z products, which becomes a parameterized `PauliEvolutionGate`.
"""),
    code("""
enc = CompactRouting(problem)
print(enc.describe())
print(enc.hamiltonian[:6], "...")
"""),
    code("""
solver = QAOASolver(reps=3, shots=4096)
qc = solver.ansatz(enc)
qc.draw("mpl", fold=-1, scale=0.6)
"""),
    md("## Train and run"),
    code("""
result = solver.solve(problem)
print("best route :", " → ".join(problem.names[i] for i in result.solution))
print(f"cost       : {result.objective:.2f} km   optimal: {result.is_optimal}")
print(f"P(optimal) : measured {result.optimal_rate:.1%}   ideal {result.ideal_optimal_probability:.1%}   random {result.random_optimal_probability:.1%}")
print(f"amplification over random guessing: {result.amplification:.1f}x")
print("execution check:", result.execution_check)
print("compiled circuit:", {k: result.circuit_stats['compiled'][k] for k in ('depth', 'two_qubit_gates')})
"""),
    code("""
fig, ax = plt.subplots(1, 2, figsize=(12, 3.6))
h = np.array(result.history); ax[0].plot(h, lw=.6, alpha=.5, label="evaluation"); ax[0].plot(np.minimum.accumulate(h), lw=2, label="best so far")
ax[0].set(title="CVaR training (multi-start COBYLA)", xlabel="circuit evaluation", ylabel="CVaR"); ax[0].legend()
top = result.top_solutions[:10]
ax[1].bar(range(len(top)), [t["probability"] for t in top], color=["tab:green" if t["optimal"] else "tab:purple" for t in top])
ax[1].axhline(result.random_optimal_probability, ls="--", c="tab:orange", label="random valid route")
ax[1].set(title="Measured routes (green = optimal)", xlabel="route rank", ylabel="probability"); ax[1].legend()
plt.tight_layout()
"""),
    md("""
## The textbook one-hot encoding (for comparison)

x[i,p] = 1 if stop i is at position p: 16 qubits for 4 stops. Row constraints are kept by the XY mixer, column constraints by a penalty. It is the standard formulation in many papers, and at this depth it does **not** beat random. That is why the compact encoding exists.
"""),
    code("""
onehot = QAOASolver(reps=3, restarts=3, encoding="onehot").solve(problem)
for name, r in [("compact", result), ("one-hot", onehot)]:
    print(f"{name:8s} qubits={r.encoding['num_qubits']:2d}  valid shots={r.valid_rate:6.1%}  "
          f"optimal shots={r.optimal_rate:6.1%}  amplification={r.amplification:4.1f}x  "
          f"2q gates={r.circuit_stats['compiled']['two_qubit_gates']}")
"""),
]

placement = [
    md("""
# 2 · Ambulance placement: maximal covering location

We have **10 candidate stations** and **64 neighbourhoods** with a population each. Open **3** ambulance stations so that the most people live within **5 minutes** of one.

This is the Maximal Covering Location Problem (Church & ReVelle, 1974), a standard model in emergency-service planning. It fits QAOA well:

* one qubit per candidate site, so **n qubits**;
* start in the **Dicke state** |D¹⁰₃⟩, an equal superposition of every way to choose 3 sites, prepared with O(nk) gates;
* a **ring-XY mixer** moves amplitude between sites without changing how many are open, so **every shot is a valid plan**;
* the cost is coverage written with Z and ZZ terms only (second-order inclusion–exclusion), so the gate count stays polynomial.
"""),
    SETUP,
    code("""
from qroute import PlacementProblem, QAOASolver, Placement, placement_baselines, haversine_km
from qroute.circuits import dicke_state

rng = np.random.default_rng(2003)
base = np.array([17.40, 78.47])
centres = rng.normal(0, 0.06, (8, 2))
demand = np.concatenate([c + rng.normal(0, 0.02, (8, 2)) for c in centres])
sites = rng.normal(0, 0.06, (10, 2))
minutes = np.array([[haversine_km(*(base + d), *(base + s)) * 1.3 / 30 * 60 for s in sites] for d in demand])
population = rng.integers(200, 6000, len(demand))
problem = PlacementProblem(minutes, population, k=3, radius=5.0)
for name, b in placement_baselines(problem).items():
    print(f"{name:6s} sites={b['sites']}  coverage={b['coverage']:.1%}  mean travel={b['mean_nearest']:.1f} min")
"""),
    md("## The Dicke state: all 120 valid plans in superposition"),
    code("""
dicke_state(5, 2).draw("mpl", scale=0.6)
"""),
    code("""
result = QAOASolver(reps=3, shots=4096).solve(problem)
print("QAOA sites       :", result.solution, f"coverage {problem.coverage(result.solution):.1%}")
print("optimal?         :", result.is_optimal)
print(f"valid shots      : {result.valid_rate:.0%}")
print(f"P(optimal plan)  : measured {result.optimal_rate:.1%} vs random {result.random_optimal_probability:.2%} -> {result.amplification:.1f}x")
print("execution check  :", result.execution_check["consistent"])
print("2-qubit gates    :", result.circuit_stats["compiled"]["two_qubit_gates"])
"""),
    code("""
fig, ax = plt.subplots(figsize=(6.5, 6))
pts = base + demand; s = base + sites
covered = problem.cover[:, result.solution].any(axis=1)
ax.scatter(pts[:, 1], pts[:, 0], s=population / 40, c=np.where(covered, "tab:green", "tab:gray"), alpha=.6, label="neighbourhoods (size = population)")
ax.scatter(s[:, 1], s[:, 0], marker="^", s=90, c="lightgray", edgecolors="k", label="candidate sites")
ax.scatter(s[result.solution, 1], s[result.solution, 0], marker="^", s=220, c="tab:red", edgecolors="k", label="QAOA: open here")
ax.set(xlabel="longitude", ylabel="latitude", title=f"{problem.coverage(result.solution):.0%} of population within 5 min"); ax.legend(loc="lower left", fontsize=8)
"""),
    md("""
### Honest note
At this size the classical greedy algorithm also finds the optimum almost always (see `docs/benchmarks.md`). The point is not to beat greedy. It is a formulation whose every shot is feasible, whose gate count is polynomial, and which amplifies the optimum many times over random. Those are the properties that matter for running on real hardware.
"""),
]

hardware = [
    md("""
# 3 · From simulator to IBM Quantum hardware

`QAOASolver.solve` accepts **any** Qiskit `SamplerV2`. When the sampler wraps a backend, the circuit is transpiled for that backend's target (native gates, qubit connectivity) automatically.

We go in three steps:
1. ideal Aer simulation,
2. a **fake IBM backend**: the real device's coupling map and calibrated noise, simulated locally (no account needed),
3. a **real IBM Quantum processor** (needs a free IBM Quantum account).
"""),
    SETUP,
    code("""
from qroute import RoutingProblem, QAOASolver
from qiskit_ibm_runtime import SamplerV2
from qiskit_ibm_runtime.fake_provider import FakeTorino

problem = RoutingProblem.from_coordinates([(17.3616, 78.4747), (17.3713, 78.4804), (17.3833, 78.4011),
                                           (17.4062, 78.4691), (17.4239, 78.4738), (17.4435, 78.3772)],
                                          detour_factor=1.3)
solver = QAOASolver(reps=3, shots=4096)
ideal = solver.solve(problem)
backend = FakeTorino()
sampler = SamplerV2(mode=backend)
sampler.options.simulator.seed_simulator = 42
noisy = solver.solve(problem, sampler=sampler)
for name, r in [("ideal Aer", ideal), (backend.name, noisy)]:
    c = r.circuit_stats["compiled"]
    print(f"{name:12s} optimal shots {r.optimal_rate:6.1%}  amplification {r.amplification:4.1f}x  "
          f"2q gates {c['two_qubit_gates']:4d}  depth {c['depth']:4d}  check: {'pass' if r.execution_check['consistent'] else 'noise (z=%.1f)' % r.execution_check['z_score']}")
"""),
    md("""
The noise model brings the success rate down but keeps it above random, and the execution check flags that the device did not reproduce the ideal state. That is what we expect on real hardware too.

## Running on a real IBM processor

1. Create a free account at [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com) and save your credentials once:

```python
from qiskit_ibm_runtime import QiskitRuntimeService
QiskitRuntimeService.save_account(channel="ibm_quantum_platform", token="<API key>", instance="<CRN>")
```

2. Then (keep circuits small; the free plan has about 10 minutes of QPU time per month):
"""),
    code("""
import os
from qiskit_ibm_runtime import QiskitRuntimeService

try:
    service = QiskitRuntimeService()
    real = service.least_busy(operational=True, simulator=False)
except Exception as exc:
    real = None
    print("No IBM Quantum account configured here - skipping the hardware run.")

if real is not None:
    sampler = SamplerV2(mode=real)
    sampler.options.dynamical_decoupling.enable = True
    sampler.options.twirling.enable_gates = True
    hw = solver.solve(problem, sampler=sampler)
    print(real.name, "job", hw.job_id, f"optimal shots {hw.optimal_rate:.1%}  amplification {hw.amplification:.1f}x")
"""),
]

for name, cells in [("01_routing", routing), ("02_ambulance_placement", placement), ("03_ibm_hardware", hardware)]:
    nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
    NotebookClient(nb, timeout=900, kernel_name="python3", resources={"metadata": {"path": str(HERE)}}).execute()
    nbf.write(nb, HERE / f"{name}.ipynb")
    print("executed", name)
