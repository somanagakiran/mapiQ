FROM python:3.12-slim

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY qroute qroute
COPY backend backend
COPY frontend frontend
COPY docs/hardware-runs.jsonl docs/hardware-runs.jsonl

ENV PORT=5000 PYTHONUNBUFFERED=1
EXPOSE 5000
# Pass QISKIT_IBM_TOKEN (and QISKIT_IBM_INSTANCE) at runtime to enable real IBM hardware.
CMD ["sh", "-c", "gunicorn --chdir backend --workers 1 --threads 4 --timeout 0 -b 0.0.0.0:${PORT} app:app"]
