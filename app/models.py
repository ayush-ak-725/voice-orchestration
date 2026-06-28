"""Immutable domain models.

Single Responsibility: these types only describe data, no behaviour.
Frozen dataclasses make routing results safe to pass around and cache.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Pattern


@dataclass(frozen=True, slots=True)
class Intent:
    """A single regex -> system-prompt mapping loaded from config."""

    id: str
    prompt: str
    priority: int = 0
    patterns: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class CompiledIntent:
    """An Intent with its patterns pre-compiled for fast matching."""

    intent: Intent
    regexes: tuple[Pattern[str], ...]


@dataclass(frozen=True, slots=True)
class RouteResult:
    """Outcome of routing one user utterance."""

    intent_id: str
    system_prompt: str
    matched: bool  # False => fallback was used
    utterance: str
