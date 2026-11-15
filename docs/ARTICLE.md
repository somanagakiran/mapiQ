# Encoding matters more than depth: QAOA for routing and ambulance placement on Qiskit 2

*A technical write-up of the `qroute` library and the MapiQ app. Draft for Medium, dev.to or the Qiskit community. Edit it into your own voice before publishing.*

---

## The question

Can a small, noisy quantum computer do anything useful for logistics problems such as ordering delivery stops or siting ambulances? Rather than argue, I built the full pipeline (encoding, training, compilation, execution on IBM device models, decoding and grading against exact solvers) and measured it.

Short answer: **no quantum speed-up at these sizes.** But clear, repeatable differences between formulations, and a precise picture of where hardware noise ends the advantage.

## 1. Three ways to put a problem on qubits

**One-hot permutation QUBO (the textbook).** For *k* stops to order, qubit *x(i,p)* means "stop *i* at position *p*", so you need *k²* qubits. Penalties punish invalid assignments. Even with a constraint-preserving ring-XY mixer started from W states (Hadfield et al.), at 16 qubits and *p = 3* QAOA sampled the optimal route **less often than random guessing (0.4×)**. The penalty terms dominate the energy landscape.

**Compact Lehmer encoding.** Index all *k!* orders in the factorial number system and store the index in binary: ⌈log₂ k!⌉ qubits (24 routes → 5 qubits). Spare basis states alias onto valid routes, so **every shot is a valid route**. The diagonal cost table is expanded into Pauli-Z strings with a fast Walsh–Hadamard transform, giving a parameterized `PauliEvolutionGate`. Result: **6.1× amplification** of the optimum at 6 stops.
*Caveat:* building that cost operator needs the cost of every route, and the gate count grows exponentially (3,066 two-qubit gates at 8 stops). It demonstrates qubit efficiency, not scalability.

**Maximal covering placement.** Choose *k* of *n* candidate sites so as to maximise the population within *N* minutes. One qubit per site. Start in the Dicke state |Dⁿₖ⟩ (deterministic Bärtschi–Eidenbenz circuit, O(nk) gates, verified at fidelity 1.0) and mix with a ring-XY mixer, which preserves Hamming weight, so **every shot opens exactly k sites**. Coverage is approximated to second order (inclusion–exclusion) with Z and ZZ terms only, so gates grow polynomially. Samples are always graded with the exact coverage. Result: **6–21× amplification** on 8–14 qubits.

## 2. Training without burning hardware time

The cost layer exp(−iγH) is diagonal, so in a statevector simulation it is a single element-wise phase multiply, and the mixers are batched 1- and 2-qubit rotations. That makes thousands of CVaR evaluations (multi-start COBYLA) take seconds. A unit test checks this simulator against `qiskit.quantum_info.Statevector` to ~1e-15 for every encoding.

The trained angles are then bound into a real Qiskit circuit and executed. **A bug worth sharing:** `QuantumCircuit.assign_parameters(list)` matches values to parameters in *sorted* order, and "β" sorts before "γ". My angles were silently swapped. A built-in check caught it: the executed circuit's mean energy was compared with the trained state's exact expectation (a z-test), and it failed. Always bind by name.

## 3. Compiling for real processors

Two exact implementations of the cost layer exist: a Pauli-evolution circuit and a single `DiagonalGate`. Which is cheaper depends on the Hamiltonian's structure, so the solver compiles both with the preset pass manager and keeps the one with fewer two-qubit gates. For compact routing this halved the circuit at 8 stops (6,030 → 3,066 two-qubit gates).

A second trap: Aer's `SamplerV2` exposes an `AerSimulator` target that accepts arbitrary diagonal gates natively, so the "compiled" circuit reported **0** two-qubit gates. For honest numbers, ideal runs are compiled to a hardware basis (`rz, sx, x, cx`).

## 4. Noise

On IBM Torino's real calibration data (calibrated noise from a real 133-qubit Heron device), with transpiler and simulator seeds fixed:

| Circuit | 2-qubit gates (ideal → device) | Optimal shots ideal → noisy | Amplification (noisy) |
|---|---|---|---|
| Route, 6 stops | 90 → 157 | 22.9% → 11.7% | 2.8× |
| Placement, 2 of 6 | 70 → 120 | 26.4% → 14.2% | 2.1× |
| Placement, 3 of 8 | 145 → 276 | 25.9% → 9.8% | 0.9× |

Routing onto the heavy-hex/Heron coupling map roughly doubles the two-qubit gates. Somewhere around 200–250 two-qubit gates, the advantage over random guessing disappears.

## 5. Larger problems: Q-LNS

For 10–14 stops, a Quantum Large Neighbourhood Search slides a window of blocks (1–3 consecutive stops each) along the route and re-orders the blocks with a ≤ 5-qubit QAOA circuit, which is an or-opt / 3-opt style move. QAOA-only Q-LNS reached the exact optimum on 4 of 6 instances. Alternating with classical 2-opt, it beat plain 2-opt on 5 of 6. To be precise: the gain comes from the neighbourhood, and QAOA is the solver for each tiny window. An exhaustive classical solve of the same windows would find the same moves.

## 6. What I would tell someone starting out

1. Spend your time on the **encoding and mixer**, not on more layers.
2. **Grade against exact solvers** and report amplification over random; "the answer was optimal" alone means little when a random guess has a 1-in-24 chance.
3. **Seed everything** (instances, transpiler, noisy simulation) or your tables will not reproduce.
4. Build a **self-check** that the circuit you executed is the one you trained.

## Code

- Library: `qroute` (MIT). Works with any Qiskit `SamplerV2`, including Qiskit Runtime.
- App: MapiQ, a 3D map UI with live pipeline, processor calibration view and run ledger.
- Benchmarks and tutorials reproduce every number above.

https://github.com/somanagakiran/mapiQ

### References
Farhi et al. 2014 · Hadfield et al. 2019 · Barkoutsos et al. 2020 · Bärtschi & Eidenbenz 2019 · Glos et al. 2022 · Church & ReVelle 1974 · Lucas 2014
