# Archive

Earlier prototypes, kept for history. They are not used by the current app.

- `legacy-backends/12.py`: v2.3 Flask backend. Its QAOA path always failed on Qiskit 2.x (it used the removed V1 `Sampler`) and silently fell back to a classical solver. Its "vehicle fit" analysis was based on `random.uniform`, not real road data.
- `legacy-backends/q2b.py`, `quantum_backend.py`, `main.py`: earlier backend iterations and the first prototype script.
- `legacy-frontends/*.html`: UI iterations. `q2.html` was the last full version (live tracking, waypoint dialog).
- `quantum-maze/index.html`: a separate quantum path-planning maze simulation.

The current implementation lives in `backend/` and `frontend/`.
