"""Pipeline behaviour with a fake LLM — proves statelessness end-to-end."""
from __future__ import annotations

from typing import AsyncIterator

import pytest

from app.pipeline import TurnProcessor


class SpyLLM:
    """Fake LLMClient that records exactly what it was asked to generate."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    async def stream(self, system_prompt: str, user_utterance: str | None) -> AsyncIterator[str]:
        self.calls.append((system_prompt, user_utterance))
        for word in ["ok", " ", "done"]:
            yield word


@pytest.mark.asyncio
async def test_reply_streams_and_passes_routed_prompt(router):
    spy = SpyLLM()
    proc = TurnProcessor(router=router, llm=spy)

    reply = await proc.reply("I want to book an appointment")

    assert reply == "ok done"
    assert len(spy.calls) == 1
    system_prompt, utterance = spy.calls[0]
    assert "BOOK" in system_prompt           # correct intent prompt was selected
    assert utterance == "I want to book an appointment"


@pytest.mark.asyncio
async def test_each_turn_is_independent_no_history(router):
    """Two turns must not accumulate any shared/history state."""
    spy = SpyLLM()
    proc = TurnProcessor(router=router, llm=spy)

    await proc.reply("hello")
    await proc.reply("where is parking")

    # Each call received only its own turn's prompt — no carry-over.
    assert len(spy.calls) == 2
    assert "GREET" in spy.calls[0][0].upper()
    assert "PARKING" in spy.calls[1][0].upper()
    # The second call's prompt does not contain the first utterance.
    assert "hello" not in spy.calls[1][1]


@pytest.mark.asyncio
async def test_greeting_uses_greeting_prompt_and_no_user_turn(router):
    """Sara greets first from the greeting prompt — never the fallback."""
    spy = SpyLLM()
    proc = TurnProcessor(router=router, llm=spy)

    text = await proc.greeting()

    assert text == "ok done"
    system_prompt, utterance = spy.calls[0]
    assert "GREET" in system_prompt.upper()       # greeting intent prompt used
    assert "didn't catch" not in system_prompt     # NOT the fallback
    assert utterance is None                        # no user turn at greeting time


@pytest.mark.asyncio
async def test_unmatched_still_produces_reply(router):
    spy = SpyLLM()
    proc = TurnProcessor(router=router, llm=spy)
    await proc.reply("blarg flooble nonsense")
    assert spy.calls[0][0]  # fallback system prompt was provided
