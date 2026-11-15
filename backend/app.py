#!/usr/bin/env python3
"""MapiQ - API server (built on the qroute package).

    python backend/app.py        ->  http://localhost:5000

GET  /api/health              versions, devices, IBM availability
POST /api/route               start a routing job        -> {job_id}
POST /api/place               start a placement job      -> {job_id}
GET  /api/jobs/<id>           live progress / result
POST /api/landscape           exact p=1 energy landscape
GET  /api/chips/<name>        processor topology + calibration
GET  /api/ledger              recorded runs
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "qroute" / "src"))   # works without pip install too

import chips  # noqa: E402
import ledger  # noqa: E402
import service  # noqa: E402
from jobs import JobManager, sanitize  # noqa: E402

FRONTEND = HERE.parent / "frontend"
VERSION = "5.2.0"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mapiq")


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
    origins = os.environ.get("QMP_CORS_ORIGINS", "*")
    CORS(app, resources={r"/api/*": {"origins": origins.split(",") if origins != "*" else "*"}})
    jobs = JobManager(workers=int(os.environ.get("QMP_WORKERS", "2")))

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise service.BadRequest("request body must be a JSON object")
        return data

    @app.errorhandler(service.BadRequest)
    def bad_request(e):
        return jsonify({"success": False, "error": str(e)}), 400

    @app.get("/api/health")
    def health():
        import qiskit
        import qiskit_aer
        import qroute
        try:
            import qiskit_ibm_runtime
            runtime = qiskit_ibm_runtime.__version__
        except ImportError:
            runtime = None
        return jsonify({"success": True, "version": VERSION, "qroute": qroute.__version__,
                        "qiskit": qiskit.__version__, "qiskit_aer": qiskit_aer.__version__,
                        "qiskit_ibm_runtime": runtime,
                        "devices": {"aer": True, "chips": [{k: v for k, v in c.items() if k != "cls"} for c in chips.available_chips()],
                                    "ibm": bool(runtime) and service.ibm_configured()},
                        "limits": {"stops": service.MAX_STOPS, "sites": service.MAX_SITES,
                                   "noisy_qubits": service.NOISY_MAX_QUBITS}})

    def submit(runner, planner, data):
        planner(data)                       # validate now -> immediate 400s

        def task(d, progress):
            result = runner(d, progress)
            result["ledger"] = ledger.record(result)
            return result
        job_id = jobs.submit(task, data)
        log.info("job %s %s device=%s", job_id, runner.__name__, data.get("device", "aer"))
        return jsonify({"success": True, "job_id": job_id}), 202

    @app.post("/api/route")
    def route():
        return submit(service.run_route, service.route_plan, body())

    @app.post("/api/place")
    def place():
        return submit(service.run_place, service.place_plan, body())

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        j = jobs.get(job_id)
        if j is None:
            return jsonify({"success": False, "error": "unknown job"}), 404
        return jsonify(sanitize({"success": j["status"] != "error", **j}))

    @app.post("/api/landscape")
    def landscape():
        return jsonify(sanitize({"success": True, **service.run_landscape(body())}))

    @app.get("/api/chips/<name>")
    def chip(name):
        if chips.model_class(name) is not None:
            backend = chips.fake_backend(name)
        elif name.startswith("ibm_") and service.ibm_configured():
            backend = service.ibm_service().backend(name)
        else:
            raise service.BadRequest(f"unknown device {name!r}")
        live = not (chips.model_class(name) is not None)
        return jsonify(sanitize({"success": True, "live": live, **chips.chip_data(backend)}))

    @app.get("/api/ledger")
    def get_ledger():
        return jsonify({"success": True, "runs": ledger.read()})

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
    log.info("MapiQ %s on http://localhost:%d", VERSION, port)
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False, threaded=True)
