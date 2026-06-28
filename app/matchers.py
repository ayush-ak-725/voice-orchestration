"""Matching strategies (Strategy pattern).

ISP + OCP: `Matcher` is a tiny interface. New matching algorithms (fuzzy,
embedding-similarity, keyword) can be added as new implementations without
touching the router. The default is fast, deterministic compiled regex.
"""
from __future__ import annotations

import re
from typing import Protocol

from .models import CompiledIntent, Intent


class Matcher(Protocol):
    """Decides whether an utterance matches a compiled intent."""

    def matches(self, utterance: str, compiled: CompiledIntent) -> bool: ...


class RegexMatcher:
    """Returns True if ANY of the intent's patterns matches the utterance."""

    def matches(self, utterance: str, compiled: CompiledIntent) -> bool:
        return any(rx.search(utterance) for rx in compiled.regexes)


def compile_intent(intent: Intent, flags: int = re.IGNORECASE) -> CompiledIntent:
    """Pre-compile an intent's patterns. Fails fast on invalid regex."""
    regexes = []
    for pat in intent.patterns:
        try:
            regexes.append(re.compile(pat, flags))
        except re.error as exc:  # pragma: no cover - config-time error
            raise ValueError(f"Invalid regex in intent '{intent.id}': {pat!r} ({exc})")
    return CompiledIntent(intent=intent, regexes=tuple(regexes))
