# Learn your own project: a study guide

Read this slowly, one section a day. When you can explain each section **without looking**, you are ready for an interview. Each section ends with the questions an IBM engineer is likely to ask.

---

## Day 1: The problems

**Routing.** You have stops and must visit each once. With *k* stops to order there are *k!* orders (4 stops → 24, 7 stops → 5,040). Checking all of them quickly becomes impossible. This is the Travelling Salesman / vehicle routing family.

**Placement.** You have *n* places where you *could* put an ambulance and you can afford *k*. Each neighbourhood has people. A neighbourhood is "covered" if an ambulance can reach it within, say, 5 minutes. Pick the *k* places that cover the most people. This is the **Maximal Covering Location Problem** (Church & ReVelle, 1974), used in real emergency planning.

**Why fixed start/end?** If the van must start at the depot and end at a given place, those two are not decided by the computer. Only the middle stops are. Fewer things to decide means fewer qubits.

> **Q: Why is routing hard?** The number of orders grows like k!, faster than exponential.
> **Q: What does "exact" mean in your benchmarks?** For routing, the Held-Karp dynamic programme, which gives the guaranteed best route in O(k²·2ᵏ). For placement, trying every one of the C(n,k) choices.

---

## Day 2: Qubits and measurement (just what you need)

- A qubit is measured as 0 or 1. *n* qubits give one of 2ⁿ bitstrings, e.g. `01101`.
- Before measuring, a quantum computer holds a **superposition**: every bitstring has an amplitude, and `|amplitude|²` is the probability of seeing it.
- Running a circuit many times ("shots", e.g. 2,048) gives a histogram of results.
- **The whole game:** make the bitstring of the *best answer* appear much more often than chance.

> **Q: What is "amplification" in your results?** (How often QAOA's shots are the optimal answer) ÷ (the chance a randomly picked valid answer is optimal). 6× means six times better than guessing.

---

## Day 3: Encoding: turning answers into bitstrings

### One-hot (the textbook way)
Qubit `x[i,p] = 1` means "stop *i* is at position *p*". 4 stops → 4×4 = 16 qubits. Most of the 65,536 bitstrings are **invalid** (two stops in one slot, a stop missing), so you add **penalties** to the energy for invalid ones.
Result in our benchmarks: at 16 qubits it is **no better than random** (0.6×). The penalties drown out the real distances.

### Compact (Lehmer code), the trick in this project
Number every order 0, 1, 2, … 23 using the **factorial number system**. Order number *s* is stored in binary: 24 orders → 5 qubits. The 8 unused numbers (24–31) are mapped back onto real orders, so **every bitstring is a valid route**.
Cost: the "energy" of each bitstring comes from a table of all route lengths. As a quantum gate, that table needs up to 2ⁿ terms. So it saves **qubits**, not computation, and it does **not** scale to big problems.

### Placement encoding
One qubit per candidate site: 1 = "put an ambulance here". We only allow bitstrings with exactly *k* ones (see Day 5).

> **Q: Why is the compact encoding not a real speed-up?** Building its cost gate needs the cost of every route, which is exactly the brute-force work. It shows how few qubits you need; it does not beat classical computers.
> **Q: Then what is useful about it?** On today's small, noisy chips, fewer qubits and fewer gates matter a lot. 5 qubits run reasonably well on real hardware; 16 qubits with penalties do not.

---

## Day 4: QAOA in plain words

QAOA = Quantum Approximate Optimization Algorithm (Farhi et al., 2014). The circuit repeats two steps *p* times:

1. **Cost step `exp(−iγ·H)`**: gives every bitstring a "phase" proportional to its cost. Good and bad answers get different phases.
2. **Mixer step `exp(−iβ·M)`**: lets amplitude flow between bitstrings. Because of the phases, flows interfere so good answers pile up.

γ (gamma) and β (beta) are knobs. A **classical optimiser** (COBYLA) tries knob settings, looks at the results, and adjusts. That is why it's called *variational* or *hybrid*.

**CVaR** (Barkoutsos et al., 2020): instead of the average energy, optimise the average of the best 25% of outcomes. We want *one* great answer, not a good average, and this works better.

**Our speed trick.** Training needs thousands of circuit runs. Because the cost step is "diagonal" (it only multiplies each bitstring by a phase), we simulate it with one NumPy multiplication. Training takes seconds, and tests prove it equals Qiskit's own simulator to about 10⁻¹⁵.

> **Q: What do γ and β do?** γ sets how strongly the cost marks good and bad answers; β sets how much amplitude moves between answers.
> **Q: Why did you train on a simulator and not on hardware?** Free hardware time is about 10 minutes a month, and training needs thousands of evaluations. We train classically, then run the final circuit on the device. This is common in research, and the README says so.

---

## Day 5: Mixers that never leave the valid answers

- **X mixer** (standard): flips qubits freely, so it can turn a valid answer into an invalid one.
- **XY mixer**: swaps a `01` into a `10` between two qubits. The number of 1s **never changes**. For placement, that means "always exactly *k* ambulances". Every shot is valid.
- **Dicke state** `|Dⁿₖ⟩`: the starting point, an equal mix of *all* ways to choose *k* of *n*. We build it with the Bärtschi–Eidenbenz circuit, which needs only about n·k gates (tested: fidelity 1.0).

> **Q: Why use an XY mixer?** It preserves Hamming weight, so the search never wastes shots on invalid solutions (Hadfield et al., 2019, "Quantum Alternating Operator Ansatz").
> **Q: How do you prepare a Dicke state?** With "split & cyclic shift" blocks of CNOT and controlled-RY gates, O(nk) of them, which is far cheaper than generic state preparation.

---

## Day 6: Running on real IBM hardware

- `SamplerV2` is Qiskit's standard way to run circuits and get counts. `qroute` accepts *any* SamplerV2: Aer (simulator), a **fake backend** (real device noise, run locally), or `qiskit_ibm_runtime.SamplerV2(mode=backend)` for a **real chip**.
- **Transpiling**: real chips only have certain gates (e.g. ECR/CZ, SX, RZ) and qubits connected in a pattern (heavy-hex on Eagle, square lattice on Heron). The transpiler rewrites the circuit and adds SWAPs, so gate counts grow (90 → 155 two-qubit gates in our test).
- **Noise** reduces the success rate. Our **execution check** compares the measured average energy to the ideal one. If they differ by more than 4 standard errors, it reports "noise detected". We show this; we don't hide it.
- **Dynamical decoupling** and **Pauli twirling** are cheap error-suppression options we switch on for hardware.

> **Q: What happened on the noise model?** Amplification fell (e.g. 6.2× → 3.3×) but stayed above random, and the execution check flagged the noise.
> **Q: What is a job ID?** IBM's receipt for a hardware run. Anyone with access can look it up, which is how others can verify your results.

---

## Day 7: Hybrid Q-LNS and being honest

For 10–30 stops, one circuit is impossible. **Q-LNS** (Quantum Large Neighbourhood Search): take a few neighbouring *blocks* of stops, let QAOA re-order them (a small 5–7 qubit problem), keep the change if the route gets shorter, slide along, repeat. Optionally mix in the classical **2-opt** move. We record how many km each side saved.

**Things you must say honestly**
1. Classical computers are faster for all these sizes.
2. In the hybrid, the gain comes from the *type of move* (re-ordering blocks). A classical brute force on the same small windows would make the same moves. QAOA is the solver for each window.
3. On placement up to 14 sites, the greedy algorithm is also optimal almost every time.

> **Q: So what is your contribution?** A tested, open-source package that writes routing and placement for QAOA in hardware-friendly ways (compact encoding, Dicke + XY placement), runs on any Qiskit V2 sampler including IBM hardware, verifies its own execution, and reports honest benchmarks against exact solvers.

---

## Day 8: The app (what each screen proves)

- **Route / Coverage:** real places, real road distances (OSRM) and real facilities (OpenStreetMap). Nothing is invented. When data is missing (most Indian villages have no population tag in OSM), the app says so and weights places equally.
- **Console pipeline:** the five stages are real backend stages, reported live while the job runs.
- **Processor view:** IBM's real calibration data (T1, T2, readout error, two-qubit error) read from the Qiskit `Target`. The outlined qubits are the **physical qubits** the transpiler chose for your circuit. Ask yourself why the compiler picked those (answer: low error, good connectivity).
- **Ledger:** every run is saved. Real-hardware runs keep the IBM job id in `docs/hardware-runs.jsonl`, and **that file is your proof**. Commit it.

> **Q: How do you know the app's numbers are real?** Every number comes from a run: the ledger records it, the benchmarks reproduce it with fixed seeds, and the tests compare our simulator to Qiskit's own.
> **Q: What is the hardest bug you fixed?** γ and β were swapped when binding parameters, because Qiskit sorts parameters by name and "β" comes before "γ". Our execution check (z-test) caught it. (This is a great interview story; learn it well.)

---

## Words to know
Qubit · superposition · shot · Hamiltonian (energy operator) · diagonal · QUBO · Ising · penalty · mixer · Hamming weight · Dicke state · QAOA · CVaR · COBYLA · transpile · ISA circuit · coupling map · SWAP · two-qubit gate · noise · dynamical decoupling · twirling · SamplerV2 · Qiskit Runtime · job ID · Held-Karp · 2-opt · greedy · Maximal Covering Location Problem.

Explain each in one sentence to a friend. If you can, you understand your project.
