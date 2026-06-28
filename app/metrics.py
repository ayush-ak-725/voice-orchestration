"""In-process metrics aggregation.

Collects per-turn latency samples and success/failure counts, and computes
running aggregates (count, avg, min, max, p50, p95). Thread-safe so it works
under FastAPI's threadpool and the LiveKit worker alike.

Scope note: this is per-PROCESS in-memory state. In your deployment the voice
worker (LiveKit Cloud) and the HTTP API (Render) are separate processes, so:
  * the worker accumulates VOICE turns -> read them via its logged "AGG" summary
  * the API accumulates TEXT (/chat) turns -> read them via GET /metrics
Both use this same collector class; they just live in different processes.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field


@dataclass
class _Stat:
    """Streaming stats for one named latency metric (seconds)."""

    count: int = 0
    total: float = 0.0
    min: float = float("inf")
    max: float = 0.0
    samples: deque[float] = field(default_factory=lambda: deque(maxlen=1000))

    def add(self, value: float) -> None:
        self.count += 1
        self.total += value
        self.min = min(self.min, value)
        self.max = max(self.max, value)
        self.samples.append(value)

    def summary(self) -> dict:
        if self.count == 0:
            return {"count": 0}
        ordered = sorted(self.samples)

        def pct(p: float) -> float:
            idx = min(len(ordered) - 1, int(round((p / 100) * (len(ordered) - 1))))
            return round(ordered[idx], 3)

        return {
            "count": self.count,
            "avg": round(self.total / self.count, 3),
            "min": round(self.min, 3),
            "max": round(self.max, 3),
            "p50": pct(50),
            "p95": pct(95),
        }


class MetricsCollector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns = 0
        self._success = 0
        self._failure = 0
        self._stats: dict[str, _Stat] = {}
        self._started = time.time()

    def observe(self, name: str, value: float | None) -> None:
        """Record one latency sample (seconds) for `name`. Ignores None/negative."""
        if value is None or value < 0:
            return
        with self._lock:
            self._stats.setdefault(name, _Stat()).add(float(value))

    def record_turn(self, success: bool) -> None:
        """Count one completed turn as success or failure."""
        with self._lock:
            self._turns += 1
            if success:
                self._success += 1
            else:
                self._failure += 1

    def snapshot(self) -> dict:
        with self._lock:
            total = self._turns
            return {
                "turns": total,
                "success": self._success,
                "failure": self._failure,
                "success_rate": round(self._success / total, 4) if total else None,
                "failure_rate": round(self._failure / total, 4) if total else None,
                "uptime_seconds": round(time.time() - self._started, 1),
                "latency_seconds": {k: v.summary() for k, v in self._stats.items()},
            }

    def reset(self) -> None:
        with self._lock:
            self._turns = self._success = self._failure = 0
            self._stats.clear()
            self._started = time.time()


_collector = MetricsCollector()


def get_collector() -> MetricsCollector:
    """Process-wide singleton collector."""
    return _collector
