# syntax=docker/dockerfile:1
FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps (livekit/silero need libgomp; curl for healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY config ./config

# Non-root user
RUN useradd -m appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

# Default: run the HTTP API. Override the command to run the LiveKit worker:
#   command: python -m app.livekit_agent start
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000"]
