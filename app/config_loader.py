"""Loads and validates the regex->prompt configuration.

SRP: this module knows how to turn YAML on disk into validated domain objects,
and nothing else. The rest of the system depends on the returned objects, not
on YAML — that keeps the config format swappable (Dependency Inversion).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .models import Intent


@dataclass(frozen=True, slots=True)
class PromptConfig:
    """The full validated configuration."""

    persona: str
    fallback: Intent
    intents: tuple[Intent, ...]


class ConfigError(ValueError):
    """Raised when the configuration file is missing or malformed."""


def _require(d: dict, key: str, ctx: str) -> object:
    if key not in d:
        raise ConfigError(f"Missing required key '{key}' in {ctx}")
    return d[key]


def load_config(path: str | Path) -> PromptConfig:
    """Parse and validate the YAML config at ``path``."""
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"Config file not found: {p}")

    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ConfigError("Top-level config must be a mapping")

    persona = str(_require(raw, "persona", "config")).strip()

    fb = _require(raw, "fallback", "config")
    if not isinstance(fb, dict):
        raise ConfigError("'fallback' must be a mapping")
    fallback = Intent(
        id=str(fb.get("id", "fallback")),
        prompt=str(_require(fb, "prompt", "fallback")).strip(),
    )

    raw_intents = raw.get("intents") or []
    if not isinstance(raw_intents, list):
        raise ConfigError("'intents' must be a list")

    seen: set[str] = set()
    intents: list[Intent] = []
    for i, item in enumerate(raw_intents):
        ctx = f"intents[{i}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{ctx} must be a mapping")
        iid = str(_require(item, "id", ctx))
        if iid in seen:
            raise ConfigError(f"Duplicate intent id '{iid}'")
        seen.add(iid)

        patterns = item.get("patterns") or []
        if not isinstance(patterns, list) or not patterns:
            raise ConfigError(f"{ctx} ('{iid}') must have a non-empty 'patterns' list")

        intents.append(
            Intent(
                id=iid,
                prompt=str(_require(item, "prompt", ctx)).strip(),
                priority=int(item.get("priority", 0)),
                patterns=tuple(str(x) for x in patterns),
            )
        )

    if not intents:
        raise ConfigError("Config must define at least one intent")

    return PromptConfig(persona=persona, fallback=fallback, intents=tuple(intents))
