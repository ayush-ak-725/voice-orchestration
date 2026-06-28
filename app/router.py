"""IntentRouter — maps a user utterance to a system prompt.

This is the heart of the "grounding" requirement:
  * It is PURE and STATELESS: same utterance -> same prompt, every time.
  * It holds NO conversation history.
  * It composes `persona + intent.prompt` into the single system prompt that
    will be the ONLY context handed to the LLM for that turn.

DIP: the router depends on the `Matcher` abstraction, not a concrete one.
"""
from __future__ import annotations

from .config_loader import PromptConfig
from .logging_config import get_logger
from .matchers import Matcher, RegexMatcher, compile_intent
from .models import CompiledIntent, RouteResult

logger = get_logger(__name__)


def _oneline(text: str) -> str:
    """Collapse a multi-line prompt to a single readable line for logging."""
    return " ".join(text.split())


class IntentRouter:
    def __init__(self, config: PromptConfig, matcher: Matcher | None = None) -> None:
        self._persona = config.persona
        self._fallback = config.fallback
        self._matcher: Matcher = matcher or RegexMatcher()
        # Highest priority first; ties keep config order (stable sort).
        self._compiled: list[CompiledIntent] = sorted(
            (compile_intent(i) for i in config.intents),
            key=lambda c: c.intent.priority,
            reverse=True,
        )

    def _compose(self, intent_prompt: str) -> str:
        """The persona + per-turn task = the complete, only system prompt."""
        return f"{self._persona}\n\n# Your task for this turn\n{intent_prompt}"

    def route(self, utterance: str) -> RouteResult:
        text = (utterance or "").strip()
        if text:
            for compiled in self._compiled:
                if self._matcher.matches(text, compiled):
                    intent = compiled.intent
                    matched_pattern = next(
                        (rx.pattern for rx in compiled.regexes if rx.search(text)), "?"
                    )
                    logger.info(
                        "ROUTE matched ┐ utterance=%r\n"
                        "  id            = %s\n"
                        "  priority      = %d\n"
                        "  matched_regex = %s\n"
                        "  patterns      = %s\n"
                        "  prompt        = %s",
                        text,
                        intent.id,
                        intent.priority,
                        matched_pattern,
                        list(intent.patterns),
                        _oneline(intent.prompt),
                    )
                    return RouteResult(
                        intent_id=intent.id,
                        system_prompt=self._compose(intent.prompt),
                        matched=True,
                        utterance=text,
                    )
        # No match (or empty) -> fallback prompt.
        logger.info(
            "ROUTE fallback ┐ utterance=%r\n"
            "  id     = %s\n"
            "  prompt = %s",
            text,
            self._fallback.id,
            _oneline(self._fallback.prompt),
        )
        return RouteResult(
            intent_id=self._fallback.id,
            system_prompt=self._compose(self._fallback.prompt),
            matched=False,
            utterance=text,
        )

    def prompt_for(self, intent_id: str) -> str | None:
        """Return the composed system prompt for a specific intent id, or None."""
        for compiled in self._compiled:
            if compiled.intent.id == intent_id:
                return self._compose(compiled.intent.prompt)
        return None

    def initial_prompt(self) -> str:
        """System prompt for the very first turn (greeting), before any user input.

        Uses the configured `greeting` intent so the opening line stays
        config-driven; falls back to a built-in greeting if it's absent.
        """
        return self.prompt_for("greeting") or self._compose(
            "Greet the caller warmly as Sara from City Care Hospital and ask "
            "how you can help them today."
        )

    @property
    def intent_count(self) -> int:
        return len(self._compiled)
