"""LLM abstraction + a stateless, streaming, OpenAI-compatible client.

Design:
  * `LLMClient` (Protocol) is the abstraction the pipeline depends on (DIP).
  * `OpenAICompatibleClient` works with Groq, OpenAI, Together, or a local
    vLLM server — anything that speaks the OpenAI chat-completions API. Swap
    the provider by changing env vars only (OCP / config over code).
  * Statelessness is enforced HERE: a call only ever sends
    [system] or [system, user]. There is no message-history parameter, by
    construction it is impossible to leak conversation history into the model.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Protocol

from .logging_config import get_logger

logger = get_logger(__name__)


class LLMClient(Protocol):
    """Streams a completion from a system prompt + optional user utterance."""

    async def stream(self, system_prompt: str, user_utterance: str | None) -> AsyncIterator[str]:
        ...


@dataclass(frozen=True, slots=True)
class LLMSettings:
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.3
    max_tokens: int = 256
    # If True, the current utterance is sent as the user turn so the model can
    # extract details (names, dates). If False, ONLY the system prompt is sent.
    include_user_utterance: bool = True


class OpenAICompatibleClient:
    def __init__(self, settings: LLMSettings) -> None:
        # Imported lazily so unit tests need no network/SDK.
        from openai import AsyncOpenAI

        self._s = settings
        self._client = AsyncOpenAI(base_url=settings.base_url, api_key=settings.api_key)

    async def stream(self, system_prompt: str, user_utterance: str | None) -> AsyncIterator[str]:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if self._s.include_user_utterance and user_utterance:
            messages.append({"role": "user", "content": user_utterance})

        logger.debug(
            "LLM request: model=%s base_url=%s system_chars=%d user=%r (no history)",
            self._s.model,
            self._s.base_url,
            len(system_prompt),
            user_utterance if self._s.include_user_utterance else None,
        )
        try:
            stream = await self._client.chat.completions.create(
                model=self._s.model,
                messages=messages,  # NOTE: no history — single turn only.
                temperature=self._s.temperature,
                max_tokens=self._s.max_tokens,
                stream=True,
            )
        except Exception:
            logger.exception(
                "LLM request FAILED (model=%s base_url=%s)",
                self._s.model,
                self._s.base_url,
            )
            raise

        async for chunk in stream:
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                yield delta
