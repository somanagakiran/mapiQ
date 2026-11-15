import math

import numpy as np
import pytest
from qiskit.quantum_info import Statevector

from qroute import (CompactRouting, OneHotRouting, Placement, PlacementProblem, QAOASolver,
                    RoutingProblem, haversine_km, placement_baselines, routing_baselines, solve_qlns)
from qroute.circuits import (dicke_state, dicke_vector, diagonal_to_pauli, pauli_diagonal,
                             walsh_coefficients)
from qroute.classical import brute_force_route, exact_placement, held_karp, two_opt, nearest_neighbor
from qroute.encodings import lehmer_to_perm, perm_to_lehmer
from qroute.simulator import QAOASimulator


def routing(n, seed=0, **kw):
    rng = np.random.default_rng(seed)
    return RoutingProblem.from_coordinates(
        [(17.38 + rng.normal() * 0.05, 78.48 + rng.normal() * 0.05) for _ in range(n)], **kw)


def placement(n_sites=8, n_demand=30, k=3, seed=0, radius=8.0):
    rng = np.random.default_rng(seed)
    sites = [(17.40 + rng.normal() * 0.05, 78.47 + rng.normal() * 0.05) for _ in range(n_sites)]
    dem = [(17.40 + rng.normal() * 0.06, 78.47 + rng.normal() * 0.06) for _ in range(n_demand)]
    T = np.array([[haversine_km(*d, *s) * 1.3 / 30 * 60 for s in sites] for d in dem])
    return PlacementProblem(T, rng.integers(100, 5000, n_demand), k=k, radius=radius)


# ------------------------------------------------------------- problems / classical
def test_haversine_reference():
    assert 490 < haversine_km(17.385, 78.4867, 12.9716, 77.5946) < 510


def test_problem_validation():
    with pytest.raises(ValueError):
        RoutingProblem(np.zeros((2, 3)))
    with pytest.raises(ValueError):
        RoutingProblem(np.array([[0, -1], [1, 0]]))
    with pytest.raises(ValueError):
        PlacementProblem(np.ones((3, 4)), np.ones(3), k=4, radius=1)


@pytest.mark.parametrize("n,rt", [(6, False), (9, False), (10, True)])
def test_held_karp_is_exact(n, rt):
    p = routing(n, n, round_trip=rt)
    assert math.isclose(p.cost(held_karp(p)), p.cost(brute_force_route(p)), rel_tol=1e-12)


def test_two_opt_asymmetric_is_valid_and_not_worse():
    rng = np.random.default_rng(3)
    C = rng.uniform(1, 10, (9, 9))
    np.fill_diagonal(C, 0)
    p = RoutingProblem(C)
    g = nearest_neighbor(p)
    r = two_opt(p, g)
    assert p.is_valid(r) and p.cost(r) <= p.cost(g) + 1e-12


def test_exact_placement_beats_or_ties_greedy():
    for s in range(4):
        p = placement(seed=s)
        b = placement_baselines(p)
        assert b["exact"]["covered_weight"] >= b["greedy"]["covered_weight"]


# ------------------------------------------------------------- circuits
@pytest.mark.parametrize("n,k", [(2, 1), (4, 1), (4, 2), (6, 3), (7, 2), (9, 4)])
def test_dicke_state_is_exact(n, k):
    sv = Statevector(dicke_state(n, k)).data
    assert abs(np.vdot(dicke_vector(n, k), sv)) ** 2 == pytest.approx(1.0, abs=1e-10)


def test_walsh_roundtrip():
    d = np.random.default_rng(2).normal(size=64)
    op, kept = diagonal_to_pauli(d)
    assert kept == pytest.approx(1.0)
    assert np.allclose(pauli_diagonal(op), d - d.mean(), atol=1e-12)
    c = walsh_coefficients(d)
    assert c[0] == pytest.approx(d.mean())


def test_lehmer_bijection():
    items = [3, 1, 4, 5, 9]
    perms = {tuple(lehmer_to_perm(i, items)) for i in range(120)}
    assert len(perms) == 120
    assert all(perm_to_lehmer(lehmer_to_perm(i, items), items) == i for i in range(120))


# ------------------------------------------------------------- encodings
def test_compact_every_state_is_valid_route():
    p = routing(6, 1)
    enc = CompactRouting(p)
    assert enc.num_qubits == 5
    assert all(p.is_valid(enc.decode(s)) for s in range(32))


def test_onehot_ground_state_is_optimal():
    p = routing(5, 2)
    enc = OneHotRouting(p, mixer="x")
    route = enc.decode(int(np.argmin(enc.train_diagonal)))
    assert route is not None
    assert p.cost(route) == pytest.approx(p.cost(brute_force_route(p)))


def test_placement_decodes_only_k_hot():
    p = placement(k=3)
    enc = Placement(p)
    assert enc.decode(0b111) == [0, 1, 2]
    assert enc.decode(0b1111) is None


@pytest.mark.parametrize("build", [
    lambda: CompactRouting(routing(6, 4)),
    lambda: OneHotRouting(routing(5, 4), mixer="xy"),
    lambda: OneHotRouting(routing(5, 4), mixer="x"),
    lambda: Placement(placement(n_sites=7, k=2)),
    lambda: Placement(placement(n_sites=7, k=3), cost="exact"),
])
def test_simulator_matches_qiskit(build):
    enc = build()
    solver = QAOASolver(reps=2)
    g, b = [0.37, 1.1], [0.52, 0.21]
    circ = solver.bind(solver.ansatz(enc, measure=False), g, b)
    ref = Statevector(circ).probabilities()
    assert np.max(np.abs(QAOASimulator(enc).probabilities(g, b) - ref)) < 1e-10


def test_xy_mixer_preserves_hamming_weight():
    enc = Placement(placement(n_sites=8, k=3))
    probs = QAOASimulator(enc).probabilities([0.4, 0.9], [0.3, 0.7])
    support = np.nonzero(probs > 1e-12)[0]
    assert all(bin(int(s)).count("1") == 3 for s in support)


# ------------------------------------------------------------- end to end
def test_compact_qaoa_amplifies_optimum():
    p = routing(6, 0)
    r = QAOASolver(shots=4096).solve(p)
    assert r.valid_rate == 1.0
    assert r.is_optimal
    assert r.amplification > 3.0
    assert r.execution_check["consistent"]


def test_placement_qaoa_amplifies_optimum():
    p = placement(n_sites=9, k=3, seed=5)
    r = QAOASolver(shots=4096).solve(p)
    assert r.valid_rate == 1.0
    assert r.is_optimal
    assert r.amplification > 5.0
    assert r.execution_check["consistent"]


def test_solver_with_fake_ibm_backend():
    pytest.importorskip("qiskit_ibm_runtime")
    from qiskit_ibm_runtime import SamplerV2
    from qiskit_ibm_runtime.fake_provider import FakeManilaV2
    backend = FakeManilaV2()                  # 5-qubit device, local noisy simulation
    r = QAOASolver(reps=2, shots=2048).solve(routing(5, 3), sampler=SamplerV2(mode=backend))
    assert r.backend == backend.name
    assert r.solution is not None
    assert r.circuit_stats["compiled"]["width"] == backend.num_qubits


def test_qlns_returns_valid_improved_route():
    p = routing(11, 7)
    res = solve_qlns(p, QAOASolver(restarts=2, maxiter=80, shots=512), classical_moves=False, max_sweeps=3)
    assert p.is_valid(res.route)
    assert res.cost <= res.initial_cost + 1e-9
    assert res.max_qubits <= 5


def test_result_is_serialisable():
    import json
    r = QAOASolver(restarts=1, maxiter=30).solve(routing(5, 1))
    json.dumps(r.to_dict(), default=float)


@pytest.mark.parametrize("build", [lambda: CompactRouting(routing(6, 2)),
                                   lambda: Placement(placement(n_sites=6, k=2))])
def test_diagonal_and_pauli_cost_gates_are_the_same_unitary(build):
    enc = build()
    s = QAOASolver(reps=2)
    g, b = [0.6, 0.2], [0.3, 0.9]
    a = Statevector(s.bound_circuit(enc, g, b, "pauli").remove_final_measurements(inplace=False)).probabilities()
    d = Statevector(s.bound_circuit(enc, g, b, "diagonal").remove_final_measurements(inplace=False)).probabilities()
    assert np.max(np.abs(a - d)) < 1e-10


def test_auto_cost_gate_never_worse_than_pauli():
    p = routing(6, 0)
    auto = QAOASolver(restarts=1, maxiter=40).solve(p)
    pauli = QAOASolver(restarts=1, maxiter=40, cost_gate="pauli").solve(p)
    assert auto.circuit_stats["compiled"]["two_qubit_gates"] <= pauli.circuit_stats["compiled"]["two_qubit_gates"]


def test_result_exposes_qasm_and_layout():
    pytest.importorskip("qiskit_ibm_runtime")
    from qiskit_ibm_runtime import SamplerV2
    from qiskit_ibm_runtime.fake_provider import FakeManilaV2
    r = QAOASolver(reps=1, restarts=1, maxiter=30).solve(routing(5, 1), sampler=SamplerV2(mode=FakeManilaV2()))
    assert "OPENQASM 3" in r.qasm()
    assert len(r.physical_qubits) == r.encoding["num_qubits"]
    assert len(set(r.physical_qubits)) == len(r.physical_qubits)
    assert "isa_circuit" not in r.to_dict()
