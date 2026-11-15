# LinkedIn post: draft

**Before posting:** rewrite the first two lines in your own words, attach a 45–60 s screen recording (Coverage → "Vijayawada · Amaravati · Guntur" → Place stations → Processor view), add your GitHub link, and type the @-tags inside LinkedIn so they link properly.

---

I spent the last weeks building a quantum computing project, and I measured everything, including where quantum loses.

**MapiQ** plans delivery routes and decides where to place ambulance stations, using QAOA on Qiskit 2. It runs on simulators, on noise models of real IBM processors, and on real IBM Quantum hardware. Every answer is checked against an exact classical solver.

What I learned:

🔹 **Encoding is everything.** The textbook way to write a 6-stop route needs 16 qubits, and at depth 3 it did worse than random guessing (0.4×). Numbering every route with its Lehmer code needs only 5 qubits, every shot is a valid route, and QAOA finds the best one 6× more often than chance.

🔹 **Ambulance placement fits quantum hardware well.** One qubit per candidate site, a Dicke-state start and an XY mixer, so every shot opens exactly k stations. It reached 21× amplification on 14 qubits, using only standard two-qubit gates.

🔹 **Noise is the real enemy.** Compiled for IBM Torino's chip layout, the same circuit goes from 90 to 157 two-qubit gates, and the advantage falls to 2.8×. The app shows exactly which physical qubits were used and their calibration data, and a built-in statistical check flags the noise.

🔹 **Honest limits.** Classical algorithms are still faster at these sizes, and greedy heuristics often find the same answer. This is not a speed-up claim. It's a complete, reproducible workflow from encoding to hardware.

I packaged the quantum part as an open-source Python library, **qroute**, that works with any Qiskit SamplerV2. It has tests, tutorials and benchmarks you can rerun yourself.

🔗 Code: https://github.com/somanagakiran/mapiQ

I'd love feedback from anyone working on QAOA mixers, encodings or error mitigation.

@IBM Quantum @Qiskit

#QuantumComputing #Qiskit #IBMQuantum #QAOA #Optimization #OpenSource #Python
