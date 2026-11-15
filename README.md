# ⚛ Quantum Maps Pro

**Quantum route optimisation you can see, measure and run on real IBM quantum hardware.**

Pick stops on a live map. Quantum Maps Pro encodes the visiting order into qubits, trains a **QAOA** circuit, runs it through Qiskit **SamplerV2** on the device you pick (ideal simulator, the calibrated noise model of a real IBM processor, or **real IBM Quantum hardware**) and grades every answer against an exact classical solver.

![Python](https://img.shields.io/badge/python-3.11%20|%203.12%20|%203.13-blue)
![Qiskit](https://img.shields.io/badge/Qiskit-2.x-6929C4)
![Primitives](https://img.shields.io/badge/primitives-SamplerV2-6929C4)
![License](https://img.shields.io/badge/license-MIT-green)

## Repository layout

| Folder | What it is |
|---|---|
| [`qroute/`](qroute/) | **The quantum library**: an installable Python package (`pip install -e qroute`) with QAOA for routing and facility placement, usable with any Qiskit `SamplerV2`, including IBM Quantum hardware. Tests, tutorials and benchmarks are in that folder. |
| [`backend/`](backend/), [`frontend/`](frontend/) | **The Quantum Maps Pro app**: a Flask API and a map-based UI. (The app currently uses its own engine in `backend/quantum_engine`; it is being moved onto `qroute`.) |
| [`docs/`](docs/) | Study guide, benchmark results, launch material. |
| [`archive/`](archive/) | Earlier prototypes. |

> **Honesty first.** At these sizes classical solvers are faster. This project does not claim a quantum speed-up. It is a complete, measured quantum-optimisation workflow: encoding, variational training, hardware-aware compilation, noisy and real-device execution, verification and benchmarking, all wrapped in a usable app. Every number below comes from `python backend/benchmarks.py`.

---

## What makes it different

| | |
|---|---|
| 🧮 **Qubit-efficient encoding** | Routes are indexed by their **Lehmer code** (factorial number system): `k` stops to order need only ⌈log₂ k!⌉ qubits. A 6-stop trip fits in **5 qubits** instead of 16, and **every shot is a valid route**. |
| 🔒 **Constraint-preserving QAOA** | The textbook one-hot QUBO (k² qubits) is included too, with a **ring-XY mixer** started from W states, so every stop always occupies exactly one slot (Hadfield et al., *Quantum Alternating Operator Ansatz*). |
| ⚡ **Fast variational loop** | The cost Hamiltonian is diagonal, so each cost layer is one element-wise phase on a vectorised NumPy statevector. That makes multi-start COBYLA, **CVaR** objectives and full energy-landscape scans interactive. Results match Qiskit `Statevector` to ~1e-16 (unit-tested). |
| 🖥 **Three execution targets** | `aer` ideal simulation · `noisy`: transpiled to a **real IBM heavy-hex / Heron coupling map** with its calibrated noise (FakeTorino, FakeFez, FakeSherbrooke…) · `ibm`: **real IBM Quantum QPU** via Qiskit Runtime with dynamical decoupling and Pauli twirling. |
| ✅ **Self-verifying execution** | The mean energy sampled from the executed circuit is tested against the exact expectation (z-score). Hardware noise shows up as a **failed check**; it is never hidden. |
| 🧩 **Hybrid Q-LNS for big trips** | Quantum Large Neighbourhood Search: QAOA re-orders **blocks of 1–3 stops** (or-opt / 3-opt style segment exchanges) with ≤ 7-qubit circuits, optionally alternating with classical 2-opt. The quantum and classical km saved are tracked **separately**. |
| 📊 **Quantum Lab UI** | Live convergence chart while the job runs, measurement histogram (bitstrings → routes), circuit stats (logical vs compiled depth, 2-qubit gates), text diagram, **OpenQASM 3 download**, (γ, β) energy-landscape heatmap, benchmark table. |
| 🗺 **Real maps** | OSRM road-network distance matrices (car / bike / foot), road-snapped geometry, place search, nearby places, drag-to-edit stops, live GPS tracking, simulated drive, export to Google Maps / JSON. |

## Results

Random city-scale instances, 5 seeds each, 2,048 shots. *Random valid route* = the chance of picking the optimum among all valid orders. *Amplification* = how much more often QAOA samples the optimal route than random guessing would.

| Stops | Encoding | Qubits | Device | Random valid route | QAOA P(opt), ideal state | Optimal shots, measured | Amplification, measured | Best sampled = optimum | 2-qubit gates (compiled) | Time |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 | compact | 3 | aer | 16.7% | 34.4% | 34.3% | **2.1×** | 5/5 | 18 | 0.2s |
| 6 | compact | 5 | aer | 4.2% | 25.6% | 25.7% | **6.2×** | 5/5 | 90 | 0.7s |
| 7 | compact | 7 | aer | 0.8% | 5.9% | 5.7% | **6.8×** | 5/5 | 378 | 1.5s |
| 8 | compact | 10 | aer | 0.1% | 0.6% | 0.7% | **4.8×** | 5/5 | 3066 | 2.3s |
| 6 | compact | 5 | noisy | 4.2% | 25.6% | 13.8% | **3.3×** | 5/5 | 155 | 6.2s |
| 5 | onehot | 9 | aer | 16.7% | 23.4% | 22.7% | **1.4×** | 5/5 | 246 | 0.9s |
| 6 | onehot | 16 | aer | 4.2% | 2.3% | 2.5% | **0.6×** | 5/5 | 644 | 11.7s |

**Takeaways**

- The **compact encoding amplifies the optimal route 2–7×** over random guessing with 3–10 qubits, and the best sampled route was the true optimum in **every** run.
- On the **IBM Torino noise model** (heavy-hex/Heron topology, calibrated errors) the 5-qubit circuit grows from 90 to 155 two-qubit gates after routing. Measured amplification falls from 6.2× to **3.3×**, still clearly above random, and the execution check flags the noise.
- Gate count is the real limit: 8 stops already needs about 3,000 two-qubit gates, far beyond today's coherence budgets. On hardware, use 4–6 stops.
- The **one-hot textbook encoding** needs 9–16 qubits and is **no better than random at 16 qubits** (0.6×). This matches the literature on penalty-based TSP QAOA, and it is why the compact encoding exists.

### Hybrid Q-LNS on larger trips

Two random instances per size, round trips disabled, route km (lower is better).

| Stops | Greedy | 2-opt | Exact | Pure Q-LNS | Q-LNS gain | Hybrid (2-opt + QAOA) | Circuits | Time |
|---|---|---|---|---|---|---|---|---|
| 10 | 67.13 | 63.40 | 59.94 | 59.94 | −7.19 km | 59.94 | 22 | 8s |
| 10 | 69.13 | 56.98 | 56.58 | 56.58 | −12.55 km | 56.58 | 23 | 7s |
| 12 | 76.84 | 68.81 | 64.81 | 70.97 | −5.87 km | 64.86 | 37 | 10s |
| 12 | 75.88 | 60.85 | 60.85 | 60.85 | −15.03 km | 60.85 | 30 | 8s |
| 14 | 74.52 | 68.05 | 67.28 | 67.28 | −7.24 km | 67.28 | 48 | 20s |
| 14 | 71.91 | 62.55 | 62.12 | 71.91 | −0.00 km | 62.12 | 39 | 13s |

- **Hybrid (2-opt + QAOA block moves) beat plain 2-opt on 5 of 6 instances** and matched the proven optimum on 5 of 6 (the sixth is 0.08% off).
- **Pure Q-LNS** (QAOA moves only, no 2-opt) reached the exact optimum on 4 of 6 instances. On one instance it found no improving window at all and stayed at the greedy route. We report that too.
- To be precise: the gain comes from the *neighbourhood* (re-ordering blocks of stops), with QAOA as the solver for each ≤ 7-qubit sub-problem. A classical brute force over the same windows would find the same moves. The point is a working, measurable hybrid loop that can run its quantum step on hardware.

## Architecture

```mermaid
flowchart LR
  UI["Frontend<br/>Leaflet map + Quantum Lab"] -- "POST /api/solve" --> API["Flask API<br/>job runner"]
  UI -- "OSRM table / route" --> OSRM[(OSRM road network)]
  API --> SVC["service.py<br/>validate · choose solver"]
  SVC --> CL["classical.py<br/>greedy · 2-opt · Held-Karp"]
  SVC --> Q["qaoa.py<br/>train · build · execute · verify"]
  SVC --> H["hybrid.py<br/>Q-LNS block re-ordering"]
  H --> Q
  Q --> ENC["encodings.py<br/>compact (Lehmer) · one-hot QUBO"]
  Q --> DEV["devices.py · SamplerV2"]
  DEV --> AER["Aer ideal"]
  DEV --> FAKE["IBM noise model<br/>FakeTorino / FakeFez …"]
  DEV --> IBM["Real IBM Quantum QPU<br/>Qiskit Runtime"]
```

```
backend/
  app.py                  Flask API + serves the frontend
  benchmarks.py           reproducible benchmark tables (this README)
  quantum_engine/
    problem.py            routing problem, geo, transport profiles
    encodings.py          compact Lehmer encoding · one-hot QUBO + XY mixer
    qubo.py               QUBO / Ising construction, decoding, marginal (Hungarian) decoding
    qaoa.py               fast simulator, CVaR/COBYLA training, Qiskit circuit, analysis
    devices.py            Aer · fake IBM backends · Qiskit Runtime (SamplerV2)
    hybrid.py             Quantum Large Neighbourhood Search
    classical.py          nearest neighbour · 2-opt · Held-Karp exact DP
    service.py / jobs.py  request validation, background jobs with live progress
  tests/                  27 tests: physics cross-checks, solvers, API
frontend/                 index.html · app.js · styles.css (no build step)
archive/                  earlier prototypes, kept for history
```

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   ·   macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
python backend/app.py
```

Open **http://localhost:5000**, choose a demo scenario (for example *Hyderabad landmarks*), and press **Optimise route**.

Or with Docker:

```bash
docker build -t quantum-maps-pro .
docker run -p 5000:5000 quantum-maps-pro
```

### Run on real IBM Quantum hardware

1. Create a free account at [quantum.cloud.ibm.com](https://quantum.cloud.ibm.com) and copy your API key and instance CRN.
2. Start the server with the credentials in the environment. They are read server-side only and never reach the browser:

   ```bash
   export QISKIT_IBM_TOKEN="<your API key>"
   export QISKIT_IBM_INSTANCE="<your instance CRN>"   # optional
   python backend/app.py
   ```
3. In the UI pick **Device → Real IBM Quantum hardware**. The least-busy QPU is selected, the circuit is transpiled to its native gates and topology, and the IBM job id is shown live while it waits in the queue.

Use **4–6 stops** (2–5 qubits) on hardware; deeper circuits are dominated by noise on today's devices.

### Tests and benchmarks

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q                    # 27 tests
python benchmarks.py         # regenerates the tables above
```

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | Versions, available devices, IBM status |
| `POST` | `/api/solve` | Start a job, returns `{job_id}` (202) |
| `GET` | `/api/jobs/<id>` | Live progress (stage, convergence history) and final result |
| `POST` | `/api/landscape` | Exact p = 1 energy landscape over (γ, β) |

```json
POST /api/solve
{
  "locations": [{"lat": 17.3616, "lng": 78.4747, "name": "Charminar"}, ...],
  "round_trip": false,
  "transport": "driving",
  "solver": "auto",                 // auto | qaoa | hybrid | classical
  "device": "noisy",                // aer | noisy | ibm
  "backend_name": "FakeTorino",
  "qaoa": {"encoding": "compact", "reps": 3, "shots": 2048, "objective": "cvar", "cvar_alpha": 0.25},
  "distance_matrix": [[0, 2.1, ...], ...]   // optional, km (e.g. from OSRM)
}
```

## How it works

1. **Problem.** Visit every stop once, from a fixed start to a fixed end (or back to the start). Fixing the endpoints leaves `k` stops to order: `k!` valid routes.
2. **Encode.**
   - *Compact*: basis state `|s⟩` ↦ permutation `lehmer(s mod k!)`. The cost unitary `diag(e^{-iγ·E(s)})` is a Qiskit `DiagonalGate` compiled from the cost table (exponential gate count, so it shows qubit efficiency, not scalability).
   - *One-hot*: `x[i,p] = 1` iff stop `i` is at position `p`. Route length plus one-hot penalties → Ising Hamiltonian with Z/ZZ terms → `PauliEvolutionGate`. The XY mixer keeps every row one-hot.
3. **Train.** QAOA with `p` layers; parameters from a linear-ramp start plus random restarts, optimised with COBYLA on CVaR<sub>α</sub>.
4. **Execute.** Bind the angles, transpile with `generate_preset_pass_manager` for the target, and run with `SamplerV2`.
5. **Decode and verify.** Map bitstrings to routes, take the best sampled route (one-hot falls back to marginal Hungarian decoding), z-test the sampled energy against the exact expectation, and compare with Held-Karp.

## References

- Farhi, Goldstone, Gutmann, *A Quantum Approximate Optimization Algorithm* (2014)
- Hadfield et al., *From the Quantum Approximate Optimization Algorithm to a Quantum Alternating Operator Ansatz*, Algorithms 12 (2019)
- Barkoutsos et al., *Improving Variational Quantum Optimization using CVaR*, Quantum 4 (2020)
- Glos, Krawiec, Zimborás, *Space-efficient binary optimization for variational quantum computing*, npj Quantum Information 8 (2022)
- Lucas, *Ising formulations of many NP problems*, Frontiers in Physics 2 (2014)

## License

MIT. See [LICENSE](LICENSE). Map data © OpenStreetMap contributors, routing by OSRM.
