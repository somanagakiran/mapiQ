# qroute

**QAOA for vehicle routing and facility placement, built on Qiskit 2.x.**

`qroute` turns real-world logistics questions ("in which order should this van visit its stops?", "where should we put 3 ambulances so the most people are reached within 8 minutes?") into QAOA circuits. It trains them, runs them on **any Qiskit `SamplerV2`** (Aer, IBM fake backends with device noise, or real IBM Quantum hardware through Qiskit Runtime), and grades every sample against an **exact classical solver**.

```python
from qroute import RoutingProblem, QAOASolver

problem = RoutingProblem.from_coordinates([
    (17.3616, 78.4747), (17.3713, 78.4804), (17.3833, 78.4011),
    (17.4062, 78.4691), (17.4239, 78.4738), (17.4435, 78.3772),
])
result = QAOASolver(reps=3).solve(problem)        # Aer SamplerV2 by default

result.solution          # [0, 1, 3, 4, 2, 5]   best sampled route
result.is_optimal        # True                 (checked against Held-Karp)
result.amplification     # ~6x  vs. picking a valid route at random
```

On IBM hardware, pass a Runtime sampler. The circuit is transpiled for that backend's target automatically:

```python
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2
backend = QiskitRuntimeService().least_busy(operational=True, simulator=False)
result = QAOASolver(reps=2).solve(problem, sampler=SamplerV2(mode=backend))
result.job_id            # the IBM Quantum job, for verification
```

## What is in it

| Component | What it does |
|---|---|
| `CompactRouting` | Labels every visiting order by its **Lehmer code**, so *k* stops need ⌈log₂ k!⌉ qubits (6 stops → **5 qubits** instead of 16) and **every shot is a valid route**. The cost table is expanded into Pauli-Z terms with a fast Walsh–Hadamard transform, which gives a parameterized, optionally **truncated** cost Hamiltonian. |
| `OneHotRouting` | The textbook permutation QUBO (k² qubits), with W-state rows and a **ring-XY mixer** that keeps every node in exactly one slot (Hadfield et al. 2019). |
| `Placement` | **Maximal covering location** (Church & ReVelle 1974): open *k* of *n* sites. One qubit per site, **Dicke-state** start (Bärtschi–Eidenbenz, O(nk) gates) and an XY mixer, so every shot opens exactly *k* sites. Cost is a Z/ZZ Bonferroni approximation of coverage (polynomial gates) or the exact coverage table. |
| `QAOASolver` | CVaR or expectation objective, multi-start COBYLA on a **vectorised statevector simulator** (the diagonal cost layer is one element-wise phase), then a real Qiskit circuit through `SamplerV2`. It reports measured and ideal success probability, amplification over random, and a **z-test that the executed circuit reproduces the trained state**. Noise shows up as a failed check. |
| `solve_qlns` | **Quantum Large Neighbourhood Search** for routes too large for one circuit: QAOA re-orders blocks of 1–3 stops in ≤ 7-qubit circuits, optionally alternating with 2-opt. Quantum and classical savings are tracked separately. |
| `routing_baselines`, `placement_baselines` | Greedy, 2-opt, Held-Karp DP and exhaustive placement: the ground truth every result is graded against. |

## Results

Measured with `qroute` 0.1.0 (Aer `SamplerV2`, 2,048 shots). *Amplification* is the fraction of shots that hit the optimum divided by the chance that one random valid solution is optimal. See [`docs/benchmarks.md`](docs/benchmarks.md) for the full tables and the script that produces them.

| Problem | Qubits | Valid shots | Optimal shots | Random | Amplification | 2-qubit gates |
|---|---|---|---|---|---|---|
| Route, 6 stops, compact | 5 | 100% | 26.0% | 4.2% | **6.2×** | 90 |
| Route, 7 stops, compact | 7 | 100% | 5.9% | 0.8% | **7.1×** | 378 |
| Route, 6 stops, onehot | 16 | not all | 1.9% | 4.2% | **0.4×** | 624 |
| Placement, 3 of 10 sites | 10 | 100% | 21.3% | 4.5% | **14.7×** | 216 |
| Placement, 4 of 14 sites | 14 | 100% | 2.6% | 0.1% | **21.0×** | 416 |
| Route, 6 stops, real IBM Torino chip noise | 5 | 100% | 11.7% | 4.2% | **2.8×** | 157 |
| Placement, 2 of 6 sites, real IBM Torino chip noise | 6 | 100% | 14.2% | 6.7% | **2.1×** | 120 |

**Honest limits.** Classical solvers are faster at all these sizes. The compact encoding's cost operator has up to 2ⁿ Pauli terms, so it demonstrates qubit efficiency rather than a scalable advantage, and truncating it removes the advantage. Penalty-based one-hot QAOA does no better than random at 16 qubits, as the literature also reports. The placement encoding is the most hardware-friendly of the three: n qubits, Z/ZZ terms only, and every shot is feasible.

## Install

```bash
pip install qroute                  # once published
pip install "qroute[ibm]"           # + qiskit-ibm-runtime for IBM hardware / fake backends
# from source
pip install -e "qroute[dev]"
```

Requires Python ≥ 3.10 and Qiskit ≥ 2.0.

## Tutorials

- [`docs/tutorials/01_routing.ipynb`](docs/tutorials/01_routing.ipynb): compact vs one-hot encodings, training, the circuit, results.
- [`docs/tutorials/02_ambulance_placement.ipynb`](docs/tutorials/02_ambulance_placement.ipynb): maximal covering location with Dicke states and XY mixers.
- [`docs/tutorials/03_ibm_hardware.ipynb`](docs/tutorials/03_ibm_hardware.ipynb): from fake backends to a real IBM Quantum processor.

## How it works (one paragraph)

The problem is turned into a diagonal cost operator H_C over basis states, together with a starting state and a mixer that never leaves the valid space (uniform for compact, W or Dicke states plus XY rotations for the others). QAOA alternates exp(−iγH_C) and the mixer *p* times. The angles are trained classically on an exact simulation; because H_C is diagonal this is a phase multiply, so thousands of evaluations take seconds. The trained circuit is built from Qiskit gates (`PauliEvolutionGate`, `XXPlusYYGate`, controlled-RY Dicke blocks), compiled by the preset pass manager for the target, and sampled. Bitstrings are decoded and scored with the true objective, never the surrogate.

## References

Farhi et al. 2014 (QAOA) · Hadfield et al., *Algorithms* 12 (2019) (alternating operator ansatz, XY mixers) · Barkoutsos et al., *Quantum* 4 (2020) (CVaR) · Bärtschi & Eidenbenz, FCT 2019 (Dicke states) · Glos et al., *npj QI* 8 (2022) (space-efficient encodings) · Church & ReVelle 1974 (maximal covering location) · Lucas 2014 (Ising formulations).

## Contributing and support

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). This project follows the [Qiskit code of conduct](CODE_OF_CONDUCT.md). It is maintained by PRATTIPATI SOMA NAGA KIRAN on a best-effort basis; expect a reply to issues within about a week.

MIT licensed.
