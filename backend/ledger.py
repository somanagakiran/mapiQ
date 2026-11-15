"""Run Ledger: an append-only record of every quantum run.

* ``backend/data/ledger.jsonl``   every run on this server (not committed)
* ``docs/hardware-runs.jsonl``    runs on real IBM Quantum hardware -- commit
  this file: each line has the IBM job id, so anyone with access to the
  instance can verify the result.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "backend" / "data" / "ledger.jsonl"
HARDWARE = ROOT / "docs" / "hardware-runs.jsonl"
_lock = threading.Lock()


def summarise(result: dict) -> dict:
    q = result.get("quantum") or {}
    sol = result["solution"]
    row = {
        "id": uuid.uuid4().hex[:10],
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": result["kind"], "mode": result["mode"],
        "device_kind": result["device"]["kind"],
        "backend": q.get("backend") or result["device"]["name"],
        "ibm_job_id": q.get("job_id"),
        "qroute": result.get("versions", {}).get("qroute"),
        "optimal": bool(sol.get("is_optimal")),
    }
    if result["kind"] == "route":
        row.update({"size": f"{len(result['stops'])} stops", "value": round(sol["km"], 3), "unit": "km",
                    "best_known": sol.get("optimal_km")})
    else:
        row.update({"size": f"{result['k']} of {len(result['sites'])} sites", "value": round(sol["coverage"], 4),
                    "unit": "coverage"})
    if q.get("type") == "qaoa":
        row.update({"qubits": q["encoding"]["num_qubits"], "shots": q["shots"],
                    "optimal_rate": q["optimal_rate"], "amplification": q["amplification"],
                    "two_qubit_gates": q["circuit_stats"]["compiled"]["two_qubit_gates"],
                    "execution_check": q["execution_check"]["consistent"]})
    elif q.get("type") == "qlns":
        row.update({"qubits": q["max_qubits"], "qaoa_calls": q["qaoa_calls"],
                    "quantum_gain_km": q["quantum_gain"]})
    return row


def record(result: dict) -> dict:
    row = summarise(result)
    line = json.dumps(row) + "\n"
    with _lock:
        LOCAL.parent.mkdir(parents=True, exist_ok=True)
        with LOCAL.open("a", encoding="utf-8") as f:
            f.write(line)
        if row["device_kind"] == "ibm" and row["ibm_job_id"]:
            with HARDWARE.open("a", encoding="utf-8") as f:
                f.write(line)
    return row


def read(limit: int = 500) -> list:
    rows = []
    for path in (LOCAL, HARDWARE):
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    unique = {r["id"]: r for r in rows}
    return sorted(unique.values(), key=lambda r: r["time"], reverse=True)[:limit]
