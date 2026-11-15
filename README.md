# Wipilo Maps

**Route planning and ambulance placement solved with QAOA on Qiskit 2.x. It runs on simulators, IBM device noise models and real IBM Quantum processors, and every answer is graded against an exact classical solver.**

![Qiskit](https://img.shields.io/badge/Qiskit-2.x-6929C4) ![Primitives](https://img.shields.io/badge/primitives-SamplerV2-6929C4) ![Python](https://img.shields.io/badge/python-3.10–3.13-3776AB) ![Tests](https://img.shields.io/badge/tests-52%20passing-2ea44f) ![License](https://img.shields.io/badge/license-MIT-green)

<!-- Add a screenshot or GIF here: docs/screenshots/app.png -->

This repository has two parts:

| | |
|---|---|
| [**`qroute/`**](qroute/) | An installable Python package: QAOA for **vehicle routing** and **facility placement** with qubit-efficient encodings, constraint-preserving mixers, and execution on **any Qiskit `SamplerV2`**, including IBM Quantum hardware. 33 tests, three executed tutorials and reproducible benchmarks. |
| [**The app**](frontend/) (`backend/` + `frontend/`) | A map-based mission-control UI built on `qroute`. Plan a route or place ambulance stations on real OpenStreetMap data, watch the quantum pipeline run live, inspect the circuit, and see **which physical qubits of an IBM processor** it ran on. |

## Results

All figures are measured and reproducible with `python qroute/benchmarks/run_benchmarks.py` (seeded instances, seeded transpiler and noise simulation). *Amplification* = how often the optimal answer appears in the measured shots, divided by the chance of picking it at random.

| Problem | Qubits | Every shot valid | Optimal shots | Random guess | **Amplification** |
|---|---|---|---|---|---|
| Ambulance placement, 4 of 14 sites | 14 | yes | 2.7% | 0.1% | **21.4×** |
| Ambulance placement, 3 of 10 sites | 10 | yes | 15.8% | 4.5% | **14.2×** |
| Route, 6 stops (compact encoding) | 5 | yes | 25.3% | 4.2% | **6.1×** |
| Route, 6 stops, **IBM Torino noise model** | 5 | yes | 11.7% | 4.2% | **2.8×** |
| Route, 6 stops (textbook one-hot QUBO) | 16 | no | 1.9% | 4.2% | **0.4×** |

**What the numbers say:**
- How you encode the problem decides everything. The textbook one-hot QUBO does worse than random. A Lehmer-code encoding packs 24 routes into 5 qubits and amplifies the optimum 6×. A Dicke-state + XY-mixer placement encoding amplifies it up to 21× with only Z/ZZ gates.
- Noise is the real limit. Mapped onto IBM Torino's heavy-hex/Heron layout, the 6-stop circuit grows from 90 to 157 two-qubit gates and the advantage drops to 2.8×. Past roughly 250 two-qubit gates it is gone. A built-in z-test flags the deviation.
- **Classical solvers are faster at every size here, and greedy coverage is also optimal on these instances.** This project does not claim a quantum speed-up. It is a complete, honest quantum-optimisation workflow, from encoding to hardware, with every claim checked.

Full tables: [`qroute/docs/benchmarks.md`](qroute/docs/benchmarks.md).

## The app

| View | What it shows |
|---|---|
| **Route** | Plan a trip of up to 30 stops on a 3D map with real road distances (OSRM). Up to 7 stops to order (9 including start and end): one QAOA circuit. Larger trips: **Q-LNS**, a hybrid that re-orders blocks of stops with ≤ 5-qubit circuits. |
| **Coverage** | Choose *k* ambulance stations from real hospitals, clinics and fire stations (OpenStreetMap), maximising the population reached within *N* minutes by road. One qubit per candidate site; every shot opens exactly *k*. |
| **Console** | The live pipeline (Encode → Train → Compile → Execute → Verify), training curve, measured shots versus random, the circuit (OpenQASM 3 download), an exact energy landscape, and a comparison with classical solvers. |
| **Drive** | Navigation-style 3D drive along the optimised route: a chase camera follows the car using real OSRM turn-by-turn directions and per-street road speeds, with live ETA and arrival at every stop. |
| **Quantum alternatives** | The other routes the quantum computer measured, drawn as faint purple routes. The brighter the route, the more often it was sampled. |
| **Processor** | The real topology and calibration (T1, T2, readout and two-qubit errors) of IBM Torino, Fez, Marrakesh, Sherbrooke and others. **Replay your compiled circuit gate by gate on the physical qubits it used**, with an estimated success probability from the calibration that predicts the noise loss you measured. |
| **Ledger** | Every run, recorded. Real-hardware runs are written to [`docs/hardware-runs.jsonl`](docs/hardware-runs.jsonl) with their IBM job id, so results can be verified. |

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
python backend/app.py                # → http://localhost:5000
```

Docker: `docker build -t wipilo-maps . && docker run -p 5000:5000 wipilo-maps`

### Real IBM Quantum hardware

1. Create a free account at [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com).
2. Save the credentials once on the machine running the server (they never reach the browser):
   ```bash
   python -c "from qiskit_ibm_runtime import QiskitRuntimeService as S; S.save_account(channel='ibm_quantum_platform', token='<API key>', instance='<CRN>')"
   ```
3. Restart the server and pick **Device → Real IBM Quantum processor**. Keep problems small (4–6 stops, or 6–8 sites); the free plan includes about 10 minutes of QPU time per month.

### Use the library directly

```python
from qroute import RoutingProblem, QAOASolver
problem = RoutingProblem.from_coordinates([(17.3616, 78.4747), (17.3713, 78.4804), (17.3833, 78.4011),
                                           (17.4062, 78.4691), (17.4239, 78.4738), (17.4435, 78.3772)])
result = QAOASolver(reps=3).solve(problem)             # any SamplerV2 via sampler=...
print(result.solution, result.is_optimal, f"{result.amplification:.1f}x")
```

## Repository layout

```
qroute/            the quantum library (package, tests, tutorials, benchmarks)
backend/           Flask API on top of qroute: jobs, chip data, run ledger
frontend/          MapLibre + vanilla JS UI (no build step); data/ holds OSM snapshots
docs/              study guide, hardware run ledger, launch material
archive/           earlier prototypes
```

## Tests

```bash
cd qroute  && pytest -q     # 33 tests: physics cross-checks against Qiskit, encodings, fake IBM backends
cd backend && pytest -q     # 19 tests: API, validation, chip data, ledger
```

## References

Farhi, Goldstone & Gutmann (2014), QAOA · Hadfield et al., *Algorithms* 12 (2019), alternating operator ansatz and XY mixers · Barkoutsos et al., *Quantum* 4 (2020), CVaR · Bärtschi & Eidenbenz, FCT (2019), Dicke states · Glos, Krawiec & Zimborás, *npj QI* 8 (2022), space-efficient encodings · Church & ReVelle (1974), maximal covering location · Lucas (2014), Ising formulations.

## License

MIT. Map data © OpenStreetMap contributors (ODbL), routing by OSRM, vector tiles by OpenFreeMap.
