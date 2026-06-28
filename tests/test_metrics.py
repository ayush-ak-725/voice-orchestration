"""Metrics collector: counts, rates, and latency aggregates."""
from __future__ import annotations

from app.metrics import MetricsCollector


def test_counts_and_rates():
    c = MetricsCollector()
    c.record_turn(True)
    c.record_turn(True)
    c.record_turn(False)
    snap = c.snapshot()
    assert snap["turns"] == 3
    assert snap["success"] == 2
    assert snap["failure"] == 1
    assert snap["success_rate"] == round(2 / 3, 4)
    assert snap["failure_rate"] == round(1 / 3, 4)


def test_latency_aggregates():
    c = MetricsCollector()
    for v in [0.1, 0.2, 0.3, 0.4, 0.5]:
        c.observe("llm_ttft", v)
    s = c.snapshot()["latency_seconds"]["llm_ttft"]
    assert s["count"] == 5
    assert s["avg"] == 0.3
    assert s["min"] == 0.1
    assert s["max"] == 0.5
    assert s["p50"] == 0.3
    assert s["p95"] == 0.5


def test_ignores_invalid_samples():
    c = MetricsCollector()
    c.observe("x", None)
    c.observe("x", -1.0)
    assert "x" not in c.snapshot()["latency_seconds"]


def test_empty_snapshot():
    snap = MetricsCollector().snapshot()
    assert snap["turns"] == 0
    assert snap["success_rate"] is None
    assert snap["latency_seconds"] == {}


def test_reset():
    c = MetricsCollector()
    c.record_turn(True)
    c.observe("a", 1.0)
    c.reset()
    snap = c.snapshot()
    assert snap["turns"] == 0 and snap["latency_seconds"] == {}
