"""HTTP layer: health, route inspection, and request validation.

These run without any LLM credentials (the /route path never calls the model).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.server import app

client = TestClient(app)


def test_health_ok():
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["intents"] >= 50


def test_route_returns_intent_and_prompt():
    r = client.post("/route", json={"utterance": "book a cardiology appointment"})
    assert r.status_code == 200
    body = r.json()
    assert body["intent_id"] == "dept_cardiology"
    assert body["matched"] is True
    assert "Sara" in body["system_prompt"]


def test_route_fallback():
    body = client.post("/route", json={"utterance": "asdfqwer zxcv"}).json()
    assert body["intent_id"] == "fallback"
    assert body["matched"] is False


def test_empty_utterance_rejected():
    assert client.post("/route", json={"utterance": ""}).status_code == 422
