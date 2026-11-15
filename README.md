# MapiQ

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
| Ambulance placement, 4 of 14 sites | 14 | yes | 2.6% | 0.1% | **21.0×** |
| Ambulance placement, 3 of 10 sites | 10 | yes | 21.3% | 4.5% | **14.7×** |
| Route, 6 stops (compact encoding) | 5 | yes | 26.0% | 4.2% | **6.2×** |
| Route, 6 stops, **real IBM Torino chip noise** | 5 | yes | 11.7% | 4.2% | **2.8×** |
| Route, 6 stops (textbook one-hot QUBO) | 16 | no | 1.9% | 4.2% | **0.4×** |

**What the numbers say:**
- How you encode the problem decides everything. The textbook one-hot QUBO does worse than random. A Lehmer-code encoding packs 24 routes into 5 qubits and amplifies the optimum 6×. A Dicke-state + XY-mixer placement encoding amplifies it up to 21× with only Z/ZZ gates.
- Noise is the real limit. Mapped onto IBM Torino's heavy-hex/Heron layout, the 6-stop circuit grows from 90 to 157 two-qubit gates and the advantage drops to 2.8×. Past roughly 250 two-qubit gates it is gone. A built-in z-test flags the deviation.
- **Classical solvers are faster at every size here, and greedy coverage is also optimal on these instances.** This project does not claim a quantum speed-up. It is a complete, honest quantum-optimisation workflow, from encoding to hardware, with every claim checked.

Full tables: [`qroute/docs/benchmarks.md`](qroute/docs/benchmarks.md).

## The app

A maps app first, with the quantum part where it matters.

| | |
|---|---|
| **Directions** | Your location is detected automatically. Search any place, add stops, pick drive / cycle / walk, and get real road routes from OpenStreetMap (OSRM) with travel time, distance, arrival per stop and turn-by-turn directions. A→B trips show alternative routes. |
| **Quantum stop order** | With 2 or more stops in between, the visiting order is optimised with QAOA (simulator, IBM device noise model, or real IBM hardware) and verified against an exact solver. The route card says in plain words how much better than random guessing the quantum computer did. |
| **Navigation** | Press *Start* for a simulated drive: a chase camera over 3D buildings, live turn instructions from OSRM, road speeds, arrival time and stop arrivals. |
| **Nearby** | Fuel, hospitals, hotels, food, ATMs and police around you, from OpenStreetMap. |
| **Emergency coverage** | Pick *k* ambulance stations from real hospitals and clinics so the most places are reachable in time. One qubit per candidate site. |
| **Quantum details** | A drawer with the training curve, measured answers versus random, the circuit (OpenQASM 3 download), comparison with classical solvers, and an energy landscape. |
| **Quantum processor** | Real IBM processor layouts and calibration. Replay your compiled circuit gate by gate on the physical qubits it used, with a calibration-based success estimate. |
| **Run history** | Every run is recorded; real-hardware runs keep their IBM job id in [`docs/hardware-runs.jsonl`](docs/hardware-runs.jsonl). |
| **Map / Satellite** | OpenFreeMap vector map, or Esri World Imagery satellite with labels. |

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
python backend/app.py                # → http://localhost:5000
```

Docker: `docker build -t mapiq . && docker run -p 5000:5000 mapiq`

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

MIT © 2026 PRATTIPATI SOMA NAGA KIRAN. Map data © OpenStreetMap contributors (ODbL), routing by OSRM, vector tiles by OpenFreeMap.
