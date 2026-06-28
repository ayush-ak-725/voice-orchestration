"""Config validation: fail fast and loud on bad config."""
from __future__ import annotations

import pytest

from app.config_loader import ConfigError, load_config


def _write(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_loads_real_config(config):
    assert config.persona
    assert config.fallback.prompt
    assert len(config.intents) >= 50  # the shipped hospital map


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.yaml")


def test_duplicate_intent_id(tmp_path):
    bad = """
persona: p
fallback: {prompt: f}
intents:
  - {id: a, prompt: x, patterns: ["foo"]}
  - {id: a, prompt: y, patterns: ["bar"]}
"""
    with pytest.raises(ConfigError, match="Duplicate"):
        load_config(_write(tmp_path, bad))


def test_intent_without_patterns_rejected(tmp_path):
    bad = """
persona: p
fallback: {prompt: f}
intents:
  - {id: a, prompt: x, patterns: []}
"""
    with pytest.raises(ConfigError, match="patterns"):
        load_config(_write(tmp_path, bad))
