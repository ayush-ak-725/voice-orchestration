# Dockerfile for deploying ONLY the LiveKit agent worker to LiveKit Cloud Agents.
# (Your default Dockerfile starts the API; this one starts the worker.)
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Runtime libs needed by silero/onnx + audio.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app ./app
COPY config ./config

# Pre-download the Silero VAD model at build time so the first call isn't slow.
RUN python -c "from livekit.plugins import silero; silero.VAD.load()" || true

# LiveKit Cloud runs the worker in production mode.
CMD ["python", "-m", "app.livekit_agent", "start"]
