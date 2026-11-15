"""Tiny in-memory background job runner with live progress."""
from __future__ import annotations

import math
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import numpy as np

JOB_TTL_S = 3600
MAX_JOBS = 200


def sanitize(obj):
    """Make results JSON-safe: numpy -> python, NaN/inf -> None."""
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return sanitize(obj.tolist())
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    return obj


class JobManager:
    def __init__(self, workers: int = 2):
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="qmp-job")
        self.jobs: dict = {}
        self.lock = threading.Lock()

    def _gc(self):
        now = time.time()
        with self.lock:
            stale = [k for k, j in self.jobs.items()
                     if j["status"] in ("done", "error") and now - j["updated"] > JOB_TTL_S]
            for k in stale:
                del self.jobs[k]
            if len(self.jobs) > MAX_JOBS:
                for k in sorted(self.jobs, key=lambda k: self.jobs[k]["updated"])[:len(self.jobs) - MAX_JOBS]:
                    del self.jobs[k]

    def submit(self, fn: Callable, *args) -> str:
        self._gc()
        job_id = uuid.uuid4().hex[:12]
        now = time.time()
        job = {"id": job_id, "status": "queued", "created": now, "updated": now,
               "progress": {"stage": "queued"}, "result": None, "error": None}
        with self.lock:
            self.jobs[job_id] = job

        def progress(p):
            job["progress"] = sanitize(p)
            job["updated"] = time.time()

        def runner():
            job["status"] = "running"
            try:
                job["result"] = sanitize(fn(*args, progress))
                job["status"] = "done"
            except ValueError as e:      # user-facing validation errors
                job["error"] = str(e)
                job["status"] = "error"
            except Exception as e:       # pragma: no cover - unexpected
                traceback.print_exc()
                job["error"] = f"{type(e).__name__}: {e}"
                job["status"] = "error"
            job["updated"] = time.time()

        self.pool.submit(runner)
        return job_id

    def get(self, job_id: str):
        return self.jobs.get(job_id)
