# Contributing to qroute

Thanks for your interest! Bug reports, new encodings, mixers, problem types and benchmark results are all welcome.

## Development setup

```bash
git clone https://github.com/<your-github-user>/quantum-maps-pro
cd quantum-maps-pro/qroute
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
```

## Ground rules

- **Every quantum claim needs a test or a benchmark.** New encodings must include a test that the fast simulator matches `qiskit.quantum_info.Statevector` (see `test_simulator_matches_qiskit`).
- **Grade with the true objective.** Surrogate Hamiltonians are fine for the circuit; results must be scored with the real cost and compared with an exact or best-known classical answer.
- **Report negative results.** If something doesn't beat random or classical baselines, say so in the docs.
- Keep compatibility with Qiskit ≥ 2.0 and the V2 primitives.

## Reproducing benchmarks

```bash
python benchmarks/run_benchmarks.py            # all tables
python benchmarks/run_benchmarks.py placement  # a single table
```

## Reporting issues

Please include your Python and Qiskit versions (`python -c "import qiskit; print(qiskit.__version__)"`), a minimal script, and the full traceback.
