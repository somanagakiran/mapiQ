import sys
import time
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import ledger
    tmp = tmp_path_factory.mktemp("ledger")
    ledger.LOCAL = tmp / "ledger.jsonl"
    ledger.HARDWARE = tmp / "hardware.jsonl"
    from app import create_app
    return create_app().test_client()


def pts(n, seed=0, spread=0.03):
    rng = np.random.default_rng(seed)
    return [{"lat": 17.40 + rng.normal() * spread, "lng": 78.47 + rng.normal() * spread, "name": f"P{i}"}
            for i in range(n)]


def wait(client, job_id, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").get_json()
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.2)
    raise TimeoutError


def test_health(client):
    j = client.get("/api/health").get_json()
    assert j["success"] and j["devices"]["aer"]
    ids = [c["id"] for c in j["devices"]["chips"]]
    assert "ibm_torino" in ids and "ibm_pittsburgh" in ids
    assert not any("fake" in c["id"].lower() or "fake" in c["label"].lower() for c in j["devices"]["chips"])


def test_route_qaoa(client):
    r = client.post("/api/route", json={"stops": pts(6), "qaoa": {"restarts": 2}})
    assert r.status_code == 202
    j = wait(client, r.get_json()["job_id"])
    assert j["status"] == "done", j["error"]
    res = j["result"]
    assert res["mode"] == "qaoa" and res["solution"]["route"][0] == 0
    assert res["quantum"]["qasm3"].startswith("OPENQASM 3")
    assert res["ledger"]["kind"] == "route"


def test_route_on_real_chip_model_reports_physical_qubits(client):
    r = client.post("/api/route", json={"stops": pts(5, 1), "device": "chip:ibm_torino",
                                        "qaoa": {"reps": 1, "restarts": 1, "maxiter": 40}})
    j = wait(client, r.get_json()["job_id"])
    assert j["status"] == "done", j["error"]
    q = j["result"]["quantum"]
    assert q["backend"] == "ibm_torino" and q["backend_label"] == "IBM Torino"
    assert len(q["physical_qubits"]) == q["encoding"]["num_qubits"]


def test_route_qlns(client):
    r = client.post("/api/route", json={"stops": pts(10, 2), "solver": "qlns", "qaoa": {"reps": 2}})
    j = wait(client, r.get_json()["job_id"], 300)
    assert j["status"] == "done", j["error"]
    assert j["result"]["quantum"]["type"] == "qlns"


def test_place(client):
    body = {"sites": pts(8, 3, 0.05), "demand": [{**p, "weight": 100 + i} for i, p in enumerate(pts(40, 4, 0.06))],
            "k": 3, "radius_min": 8, "qaoa": {"restarts": 2}}
    r = client.post("/api/place", json=body)
    assert r.status_code == 202
    j = wait(client, r.get_json()["job_id"])
    assert j["status"] == "done", j["error"]
    res = j["result"]
    assert len(res["solution"]["sites"]) == 3
    assert res["quantum"]["valid_rate"] == 1.0
    assert len(res["solution"]["assignment"]) == 40


@pytest.mark.parametrize("path,payload", [
    ("/api/route", {}),
    ("/api/route", {"stops": pts(1)}),
    ("/api/route", {"stops": [{"lat": 99, "lng": 0}, {"lat": 0, "lng": 0}]}),
    ("/api/route", {"stops": pts(4), "device": "quantum9000"}),
    ("/api/route", {"stops": pts(12), "solver": "qaoa"}),
    ("/api/route", {"stops": pts(3), "distance_matrix": [[0, 1], [1, 0]]}),
    ("/api/route", {"stops": pts(4), "device": "chip:ibm_notachip"}),
    ("/api/place", {"sites": pts(5), "demand": pts(3), "k": 5}),
    ("/api/place", {"sites": pts(14), "demand": pts(3), "k": 3, "device": "chip:ibm_torino"}),
    ("/api/place", {"sites": pts(9), "demand": pts(3), "k": 3, "device": "chip:ibm_pittsburgh"}),
])
def test_rejects_bad_input(client, path, payload):
    r = client.post(path, json=payload)
    assert r.status_code == 400 and r.get_json()["success"] is False


def test_chip_data(client):
    j = client.get("/api/chips/ibm_torino").get_json()
    assert j["name"] == "ibm_torino" and j["label"] == "IBM Torino"
    assert j["num_qubits"] == 133 and len(j["qubits"]) == 133
    assert j["two_qubit_gate"] == "cz"
    assert 0 < j["median"]["two_qubit_error"] < 0.05


def test_landscape(client):
    j = client.post("/api/landscape", json={"stops": pts(6), "resolution": 10}).get_json()
    assert j["success"] and len(j["values"]) == 10


def test_ledger_records_runs(client):
    runs = client.get("/api/ledger").get_json()["runs"]
    assert len(runs) >= 3
    assert {"route", "place"} <= {r["kind"] for r in runs}


def test_simulator_runs_have_no_job_id(client):
    j = wait(client, client.post("/api/route", json={"stops": pts(5, 9), "qaoa": {"restarts": 1, "maxiter": 30}}).get_json()["job_id"])
    assert j["result"]["quantum"]["job_id"] is None
    assert j["result"]["ledger"]["ibm_job_id"] is None


def test_device_run_includes_execution_replay(client):
    r = client.post("/api/route", json={"stops": pts(5, 11), "device": "chip:ibm_torino",
                                        "qaoa": {"reps": 1, "restarts": 1, "maxiter": 30}})
    q = wait(client, r.get_json()["job_id"])["result"]["quantum"]
    rep = q["replay"]
    used = {qb for layer in rep["layers"] for _, qs in layer for qb in qs}
    assert set(q["physical_qubits"]) <= used <= set(range(133))
    assert 0 < rep["esp"] < 1
    assert rep["gate_counts"].get("cz", 0) > 0 and rep["gate_counts"].get("measure", 0) == q["encoding"]["num_qubits"]
