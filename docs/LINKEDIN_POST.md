# LinkedIn post (draft)

Attach a 30–60 s screen recording: pick the "Hyderabad landmarks" demo → Optimise → show the live convergence chart → Measurements tab → switch Device to the IBM noise model and run again. Tag people and companies with @ in LinkedIn itself; the names below are placeholders.

---

I built a route planner whose routing step runs on a quantum computer. Then I measured it honestly. ⚛️🗺️

**Quantum Maps Pro** takes stops on a real map, encodes the visiting order into qubits, trains a QAOA circuit, and runs it through Qiskit SamplerV2 on:
• an ideal simulator
• the calibrated noise model of an IBM Torino processor
• real IBM Quantum hardware (Qiskit Runtime)

Every answer is graded against an exact classical solver.

What I learned building it:

🔹 **Encoding matters more than anything.** The textbook one-hot QUBO needs 16 qubits for a 6-stop trip, and at depth 3 it did *worse* than random guessing (0.6×). Labelling each route by its Lehmer code (factorial number system) needs only **5 qubits**, every shot is a valid route, and QAOA samples the optimal route **6.2× more often than random**.

🔹 **Noise is visible, not hidden.** On the IBM Torino noise model the same circuit grows from 90 to 155 two-qubit gates after routing onto the chip, and the advantage drops to **3.3×**. A built-in statistical check flags it automatically.

🔹 **Hybrid beats either side alone.** For 10–14 stops, QAOA re-orders blocks of stops in ≤7-qubit circuits, alternating with classical 2-opt. It beat plain 2-opt on 5 of 6 test instances.

🔹 **Be honest about scale.** Classical solvers are still faster at these sizes, and the compact encoding's gate count grows exponentially. This isn't a quantum speed-up. It's a complete, reproducible quantum-optimisation workflow you can run on real hardware today.

Under the hood: Qiskit 2.x, SamplerV2, preset pass managers, CVaR-QAOA with a constraint-preserving XY mixer, a vectorised statevector simulator for training, Held-Karp for ground truth, Flask, Leaflet and OSRM road distances. 27 tests, and every number reproduces with one command.

Code (MIT): <GitHub link>

Feedback very welcome, especially from people working on QAOA mixers and encodings.

@IBM Quantum @Qiskit @IBM Research

#QuantumComputing #Qiskit #IBMQuantum #QAOA #Optimization #OpenSource #Python
