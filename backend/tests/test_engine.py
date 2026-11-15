import itertools
import math
import time

import numpy as np
import pytest

from quantum_engine.classical import benchmark, brute_force, held_karp, nearest_neighbor, two_opt
from quantum_engine.devices import get_device
from quantum_engine.encodings import (CompactEncoding, OneHotEncoding, lehmer_to_perm,
                                      perm_to_lehmer)
from quantum_engine.hybrid import solve_hybrid
from quantum_engine.problem import RoutingProblem, haversine_km, haversine_matrix
from quantum_engine.qaoa import FastQAOASimulator, QAOAConfig, build_circuit, solve_qaoa
from quantum_engine.qubo import RoutingQUBO


def random_problem(n, seed=0, round_trip=False):
    rng = np.random.default_rng(seed)
    pts = [{"lat": 17.38 + rng.normal() * 0.05, "lng": 78.48 + rng.normal() * 0.05} for _ in range(n)]
    return RoutingProblem(haversine_matrix(pts), start=0, round_trip=round_trip)


# ------------------------------------------------------------------ geo/classical
def test_haversine_known_distance():
    # Hyderabad -> Bengaluru is ~500 km great-circle
    assert 490 < haversine_km(17.385, 78.4867, 12.9716, 77.5946) < 510


@pytest.mark.parametrize("n,rt", [(5, False), (7, False), (9, False), (10, True)])
def test_held_karp_matches_brute_force(n, rt):
    p = random_problem(n, seed=n, round_trip=rt)
    assert math.isclose(p.route_cost(held_karp(p)), p.route_cost(brute_force(p)), rel_tol=1e-9)


def test_two_opt_never_worse_than_greedy():
    for s in range(5):
        p = random_problem(12, seed=s)
        g = nearest_neighbor(p)
        assert p.route_cost(two_opt(p, g)) <= p.route_cost(g) + 1e-9
        assert p.is_valid_route(two_opt(p, g))


# ------------------------------------------------------------------ encodings
def test_lehmer_roundtrip():
    items = [4, 8, 15, 16, 23]
    seen = set()
    for i in range(math.factorial(len(items))):
        perm = lehmer_to_perm(i, items)
        assert perm_to_lehmer(perm, items) == i
        seen.add(tuple(perm))
    assert len(seen) == math.factorial(len(items))


def test_qubo_ground_state_is_optimal_route():
    p = random_problem(6, seed=3)
    q = RoutingQUBO.build(p)
    E = q.energy_vector()
    route = q.decode(int(np.argmin(E)))
    assert route is not None
    assert math.isclose(p.route_cost(route), p.route_cost(brute_force(p)), rel_tol=1e-9)


def test_qubo_energy_equals_scaled_route_cost_for_valid_states():
    p = random_problem(5, seed=1)
    q = RoutingQUBO.build(p)
    for state, route in q.feasible_states():
        assert math.isclose(q.energy_of_bits(q.bits_from_int(state)) * q.scale,
                            p.route_cost(route), rel_tol=1e-9)


def test_compact_encoding_every_state_valid():
    p = random_problem(6, seed=2)
    enc = CompactEncoding(p)
    assert enc.num_qubits == 5          # ceil(log2(4!)) = 5
    for s in range(1 << enc.num_qubits):
        assert p.is_valid_route(enc.decode(s))


@pytest.mark.parametrize("make", [
    lambda p: CompactEncoding(p),
    lambda p: OneHotEncoding(RoutingProblem(p.distances[:5, :5], start=0, end=4), mixer="xy"),
    lambda p: OneHotEncoding(RoutingProblem(p.distances[:5, :5], start=0, end=4), mixer="x"),
])
def test_fast_simulator_matches_qiskit_statevector(make):
    from qiskit.quantum_info import Statevector
    enc = make(random_problem(6, seed=4))
    sim = FastQAOASimulator(enc)
    g, b = [0.37, 1.1], [0.52, 0.21]
    ref = Statevector(build_circuit(enc, g, b, measure=False)).probabilities()
    assert np.max(np.abs(sim.probabilities(g, b) - ref)) < 1e-10


def test_xy_mixer_preserves_row_constraint():
    p = RoutingProblem(random_problem(5).distances, start=0, end=4)
    enc = OneHotEncoding(p, mixer="xy")
    probs = FastQAOASimulator(enc).probabilities([0.4, 0.9], [0.3, 0.7])
    k = enc.k
    for s in np.nonzero(probs > 1e-12)[0]:
        x = enc.qubo.bits_from_int(int(s)).reshape(k, k)
        assert np.all(x.sum(axis=1) == 1)


# ------------------------------------------------------------------ QAOA end-to-end
def test_qaoa_compact_amplifies_optimum():
    p = random_problem(6, seed=0)
    r = solve_qaoa(p, QAOAConfig(encoding="compact", shots=4096), get_device("aer"))
    assert r["feasible_rate"] == 1.0
    assert r["route"] is not None and p.is_valid_route(r["route"])
    assert r["amplification"] > 2.0            # beats random valid route
    assert r["execution_check"]["consistent"]  # Qiskit run reproduces the optimised state
    assert math.isclose(r["cost_km"], p.route_cost(brute_force(p)), rel_tol=1e-9)


def test_qaoa_onehot_runs_and_returns_valid_route():
    p = RoutingProblem(random_problem(5, seed=5).distances, start=0, end=4)  # 9 qubits
    r = solve_qaoa(p, QAOAConfig(encoding="onehot", reps=2, restarts=2, maxiter=80))
    assert r["num_qubits"] == 9
    assert r["route"] is not None and p.is_valid_route(r["route"])
    assert r["execution_check"]["consistent"]


def test_qaoa_round_trip():
    p = random_problem(5, seed=6, round_trip=True)
    r = solve_qaoa(p, QAOAConfig(restarts=2))
    assert r["route"][0] == r["route"][-1] == 0
    assert p.is_valid_route(r["route"])


def test_hybrid_produces_valid_improving_route():
    p = random_problem(11, seed=7)
    cfg = QAOAConfig(restarts=2, maxiter=100, shots=1024)
    h = solve_hybrid(p, cfg, get_device("aer"), window=4)
    assert p.is_valid_route(h["route"])
    assert h["cost_km"] <= h["initial_route_cost_km"] + 1e-9
    assert h["max_qubits_per_circuit"] <= 5


# ------------------------------------------------------------------ API
@pytest.fixture()
def client():
    from app import create_app
    return create_app().test_client()


def _pts(n, seed=0):
    rng = np.random.default_rng(seed)
    return [{"lat": 17.38 + rng.normal() * 0.03, "lng": 78.48 + rng.normal() * 0.03, "name": f"P{i}"}
            for i in range(n)]


def _wait(client, job_id, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").get_json()
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.2)
    raise TimeoutError


def test_api_health(client):
    j = client.get("/api/health").get_json()
    assert j["success"] and j["devices"]["aer"]["available"]


def test_api_solve_qaoa(client):
    r = client.post("/api/solve", json={"locations": _pts(5), "qaoa": {"restarts": 2}})
    assert r.status_code == 202
    j = _wait(client, r.get_json()["job_id"])
    assert j["status"] == "done", j["error"]
    res = j["result"]
    assert res["solver"] == "qaoa"
    assert res["solution"]["route"][0] == 0 and res["solution"]["route"][-1] == 4
    assert set(res["benchmark"]) == {"greedy", "2opt", "exact"}


@pytest.mark.parametrize("payload", [
    {},
    {"locations": [{"lat": 1, "lng": 2}]},
    {"locations": [{"lat": 100, "lng": 0}, {"lat": 0, "lng": 0}]},
    {"locations": _pts(3), "device": "quantum-cloud-9000"},
    {"locations": _pts(12), "solver": "qaoa"},
    {"locations": _pts(3), "distance_matrix": [[0, 1], [1, 0]]},
])
def test_api_rejects_bad_input(client, payload):
    r = client.post("/api/solve", json=payload)
    assert r.status_code == 400
    assert r.get_json()["success"] is False


def test_api_landscape(client):
    r = client.post("/api/landscape", json={"locations": _pts(5), "resolution": 12})
    j = r.get_json()
    assert j["success"] and len(j["values"]) == 12
