#!/usr/bin/env python3
"""Quantum Maps Pro - API server.

    python backend/app.py            # http://localhost:5000  (UI + API)

Endpoints
---------
GET  /api/health                 versions, devices, IBM availability
POST /api/solve                  start a solve job -> {job_id}
GET  /api/jobs/<job_id>          live progress / final result
POST /api/landscape              QAOA p=1 energy landscape (sync)
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

sys.path.insert(0, str(Path(__file__).resolve().parent))

from quantum_engine import __version__  # noqa: E402
from quantum_engine.devices import NOISY_MAX_QUBITS, ibm_configured, list_fake_backends  # noqa: E402
from quantum_engine.jobs import JobManager, sanitize  # noqa: E402
from quantum_engine.service import BadRequest, run_landscape, run_solve  # noqa: E402

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("quantum-maps-pro")


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    origins = os.environ.get("QMP_CORS_ORIGINS", "*")
    CORS(app, resources={r"/api/*": {"origins": origins.split(",") if origins != "*" else "*"}})
    jobs = JobManager(workers=int(os.environ.get("QMP_WORKERS", "2")))
    app.extensions["qmp_jobs"] = jobs

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise BadRequest("request body must be a JSON object")
        return data

    @app.errorhandler(BadRequest)
    def bad_request(e):
        return jsonify({"success": False, "error": str(e)}), 400

    @app.get("/api/health")
    def health():
        import qiskit
        import qiskit_aer
        try:
            import qiskit_ibm_runtime
            runtime = qiskit_ibm_runtime.__version__
        except ImportError:
            runtime = None
        return jsonify({
            "success": True, "service": "quantum-maps-pro", "version": __version__,
            "qiskit": qiskit.__version__, "qiskit_aer": qiskit_aer.__version__,
            "qiskit_ibm_runtime": runtime,
            "devices": {
                "aer": {"available": True, "label": "Ideal simulator (Qiskit Aer)"},
                "noisy": {"available": bool(list_fake_backends()), "label": "IBM device noise model",
                          "backends": list_fake_backends(), "max_qubits": NOISY_MAX_QUBITS},
                "ibm": {"available": runtime is not None and ibm_configured(),
                        "label": "Real IBM Quantum hardware"},
            },
        })

    @app.post("/api/solve")
    def solve():
        data = body()
        # validate synchronously so the client gets 400s immediately
        from quantum_engine.service import choose_solver, parse_problem, parse_qaoa_config
        problem, _ = parse_problem(data)
        cfg = parse_qaoa_config(data)
        if data.get("device", "aer") not in ("aer", "noisy", "ibm"):
            raise BadRequest("device must be aer | noisy | ibm")
        choose_solver(problem, data.get("solver", "auto"), data.get("device", "aer"), cfg)
        job_id = jobs.submit(run_solve, data)
        log.info("job %s: %d stops, solver=%s device=%s", job_id, problem.n,
                 data.get("solver", "auto"), data.get("device", "aer"))
        return jsonify({"success": True, "job_id": job_id}), 202

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        j = jobs.get(job_id)
        if j is None:
            return jsonify({"success": False, "error": "unknown job"}), 404
        return jsonify(sanitize({"success": j["status"] != "error", **j}))

    @app.post("/api/landscape")
    def landscape():
        return jsonify(sanitize({"success": True, **run_landscape(body())}))

    # ---------------------------------------------------------- frontend
    @app.get("/")
    def index():
        return send_from_directory(FRONTEND, "index.html")

    @app.get("/<path:path>")
    def static_files(path):
        if path.startswith("api/"):
            return jsonify({"success": False, "error": "not found"}), 404
        return send_from_directory(FRONTEND, path)

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    log.info("Quantum Maps Pro %s on http://localhost:%d", __version__, port)
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False, threaded=True)
