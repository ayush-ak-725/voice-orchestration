"""FastAPI service: health, routing inspection, and a text chat endpoint.

This lets you test and operate the whole routing+LLM core WITHOUT audio or
LiveKit — invaluable for CI, load testing, and debugging the regex map.
The LiveKit voice agent (livekit_agent.py) reuses the exact same TurnProcessor.
"""
from __future__ import annotations

import os
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import __version__
from .factory import build_processor, get_router
from .logging_config import get_logger
from .metrics import get_collector

logger = get_logger(__name__)

app = FastAPI(title="Voice Orchestration", version=__version__)

# Allow the React dev server (and any configured origins) to call /token, /chat.
_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _origins.strip() == "*" else [o.strip() for o in _origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)


class RouteRequest(BaseModel):
    utterance: str = Field(..., min_length=1, examples=["I want to book an appointment"])


class RouteResponse(BaseModel):
    intent_id: str
    matched: bool
    system_prompt: str


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__, "intents": get_router().intent_count}


@app.get("/metrics")
def metrics() -> dict:
    """Aggregated metrics for THIS process: turn counts, success/failure rate,
    and avg/p50/p95 latency. On the API this reflects text (/chat) turns; the
    voice worker has its own collector (see its 'AGG' log lines)."""
    return get_collector().snapshot()


@app.post("/route", response_model=RouteResponse)
def route(req: RouteRequest) -> RouteResponse:
    """Inspect which system prompt an utterance maps to (no LLM call, no creds)."""
    result = get_router().route(req.utterance)
    return RouteResponse(
        intent_id=result.intent_id,
        matched=result.matched,
        system_prompt=result.system_prompt,
    )


@app.post("/chat")
async def chat(req: RouteRequest) -> StreamingResponse:
    """Route + stream the LLM reply as plain text (Server-Sent-style chunks)."""
    processor = build_processor()

    async def gen():
        async for token in processor.stream_reply(req.utterance):
            yield token

    return StreamingResponse(gen(), media_type="text/plain")


class TokenResponse(BaseModel):
    url: str
    token: str
    room: str
    identity: str


@app.post("/token", response_model=TokenResponse)
def token() -> TokenResponse:
    """Mint a short-lived LiveKit access token for the React voice client.

    The browser cannot hold the API secret, so it asks this endpoint for a JWT
    scoped to a single room. Running the LiveKit agent worker (livekit_agent.py)
    makes Sara auto-join that room when the caller connects.
    """
    url = os.getenv("LIVEKIT_URL")
    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")
    if not (url and api_key and api_secret):
        raise HTTPException(
            status_code=503,
            detail="LiveKit not configured. Set LIVEKIT_URL, LIVEKIT_API_KEY, "
            "LIVEKIT_API_SECRET in .env.",
        )

    try:
        from livekit import api  # lazy import: keeps /route & /health dependency-free
    except ImportError as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail=f"livekit-api not installed: {exc}")

    room = f"sara-{uuid.uuid4().hex[:8]}"
    identity = f"caller-{uuid.uuid4().hex[:6]}"
    jwt = (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name("Caller")
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .to_jwt()
    )
    logger.info("TOKEN minted: room=%s identity=%s url=%s", room, identity, url)
    return TokenResponse(url=url, token=jwt, room=room, identity=identity)
