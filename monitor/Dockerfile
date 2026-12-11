# The monitoring service (taken from the old platform's lab_monitor, ADR 0042 there).
# One image; compose runs it as migrate, api and worker.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY lab_monitor ./lab_monitor

RUN useradd --system --uid 10001 app
USER app
CMD ["uvicorn", "lab_monitor.app:app", "--host", "0.0.0.0", "--port", "8000"]
