from __future__ import annotations

from pathlib import Path

import pytest

from app.config_loader import load_config
from app.router import IntentRouter

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "regex_prompts.yaml"


@pytest.fixture(scope="session")
def config():
    return load_config(CONFIG_PATH)


@pytest.fixture()
def router(config):
    return IntentRouter(config)
