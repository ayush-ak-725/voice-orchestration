"""TurnProcessor — orchestrates one conversational turn.

It is the seam between the framework (LiveKit / HTTP) and the business logic.
It depends only on abstractions: an `IntentRouter` and an `LLMClient` (DIP),
both injected. This makes the whole turn flow testable with zero network and
zero audio.

Flow (stateless, per turn):
    utterance --> router.route() --> system_prompt --> llm.stream() --> tokens
"""
from __future__ import annotations

import time
from typing import AsyncIterator

from .llm import LLMClient
from .logging_config import get_logger
from .metrics import get_collector
from .models import RouteResult
from .router import IntentRouter
from .sanitize import clean_text, sanitize_stream

logger = get_logger(__name__)


class TurnProcessor:
    def __init__(self, router: IntentRouter, llm: LLMClient) -> None:
        self._router = router
        self._llm = llm

    def route(self, utterance: str) -> RouteResult:
        """Pure routing only — useful for the /route debug endpoint and tests."""
        return self._router.route(utterance)

    async def _stream_with_timing(
        self, label: str, system_prompt: str, utterance: str | None
    ) -> AsyncIterator[str]:
        """Stream sanitized tokens while logging + recording TTFT, latency, size.

        Records the turn's success/failure and LLM timings into the metrics
        collector (covers BOTH voice and text paths, since both flow here).
        """
        collector = get_collector()
        t0 = time.perf_counter()
        ttft: float | None = None
        chars = 0
        try:
            async for token in sanitize_stream(self._llm.stream(system_prompt, utterance)):
                if ttft is None:
                    ttft = time.perf_counter() - t0
                    collector.observe("llm_ttft", ttft)
                    logger.debug("%s first token in %.3fs", label, ttft)
                chars += len(token)
                yield token
        except Exception:
            collector.record_turn(success=False)
            logger.exception("%s FAILED", label)
            raise
        total = time.perf_counter() - t0
        collector.observe("llm_total", total)
        collector.record_turn(success=True)
        logger.info(
            "%s done: ttft=%.3fs total=%.3fs chars=%d",
            label,
            ttft if ttft is not None else total,
            total,
            chars,
        )

    async def stream_reply(self, utterance: str) -> AsyncIterator[str]:
        """Route then stream the sanitized LLM reply token-by-token (low latency)."""
        result = self._router.route(utterance)
        async for token in self._stream_with_timing(
            f"REPLY[{result.intent_id}]", result.system_prompt, result.utterance
        ):
            yield token

    async def reply(self, utterance: str) -> str:
        """Convenience: collect the full reply (non-streaming consumers)."""
        text = clean_text("".join([t async for t in self.stream_reply(utterance)]))
        logger.debug("REPLY text=%r", text)
        return text

    async def stream_greeting(self) -> AsyncIterator[str]:
        """Stream the opening greeting from the greeting system prompt only.

        No user utterance and no history — this is the very first turn, so the
        LLM is grounded purely by the configured greeting prompt.
        """
        logger.info("GREETING requested")
        async for token in self._stream_with_timing(
            "GREETING", self._router.initial_prompt(), None
        ):
            yield token

    async def greeting(self) -> str:
        """Collect the full, cleaned greeting line (used by the voice agent)."""
        text = clean_text("".join([t async for t in self.stream_greeting()]))
        logger.info("GREETING text=%r", text)
        return text
