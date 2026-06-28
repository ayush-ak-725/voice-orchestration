"""Composition root (Factory).

All the "new this concrete class" decisions live here, driven by environment
variables. The rest of the codebase only sees abstractions. Changing provider,
model, or config path is a config change, not a code change.
"""
from __future__ import annotations

import os
from functools import lru_cache

# Load a local .env file (if present) into the environment so plain `uvicorn`,
# `pytest`, and scripts behave like Docker (which injects env via env_file).
# Real/exported env vars take precedence (override=False), so Docker still wins.
try:
    from dotenv import load_dotenv

    load_dotenv(override=False)
except ImportError:  # python-dotenv optional; Docker injects env without it
    pass

from .config_loader import load_config
from .llm import LLMSettings, OpenAICompatibleClient
from .logging_config import configure_logging, get_logger
from .pipeline import TurnProcessor
from .router import IntentRouter

# Configure logging as soon as the app is wired up (every entry imports factory).
configure_logging()
logger = get_logger(__name__)

DEFAULT_CONFIG_PATH = os.getenv("PROMPTS_CONFIG", "config/regex_prompts.yaml")


def build_router(config_path: str | None = None) -> IntentRouter:
    path = config_path or DEFAULT_CONFIG_PATH
    cfg = load_config(path)
    router = IntentRouter(cfg)
    logger.info("router built: %d intents from %s", router.intent_count, path)
    return router


@lru_cache(maxsize=1)
def get_router() -> IntentRouter:
    """Cached router singleton — config + regex compiled once at startup.
    Use this for routing-only paths (/health, /route) so they need no LLM creds."""
    return build_router()


def build_llm_settings() -> LLMSettings:
    return LLMSettings(
        # Defaults target Groq (lowest TTFT). Override for OpenAI / vLLM.
        base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        # "not-needed" keeps the SDK happy for keyless local servers (vLLM).
        api_key=os.getenv("LLM_API_KEY") or "not-needed",
        model=os.getenv("LLM_MODEL", "llama-3.1-8b-instant"),
        temperature=float(os.getenv("LLM_TEMPERATURE", "0.3")),
        max_tokens=int(os.getenv("LLM_MAX_TOKENS", "256")),
        include_user_utterance=os.getenv("INCLUDE_USER_UTTERANCE", "true").lower() == "true",
    )


@lru_cache(maxsize=1)
def build_processor() -> TurnProcessor:
    """Singleton processor (router + LLM). Only needed for paths that call the LLM."""
    settings = build_llm_settings()
    logger.info(
        "LLM configured: model=%s base_url=%s include_user_utterance=%s",
        settings.model,
        settings.base_url,
        settings.include_user_utterance,
    )
    llm = OpenAICompatibleClient(settings)
    return TurnProcessor(router=get_router(), llm=llm)
