"""LiveKit voice agent (3-tier: STT -> routed stateless LLM -> TTS).

KEY IDEA
--------
LiveKit's pipeline wants an `llm.LLM`. We give it a CUSTOM one (`RoutedLLM`)
that DELIBERATELY IGNORES the chat history LiveKit accumulates: it takes only
the latest user message, runs our IntentRouter, and asks the real LLM using
ONLY the selected system prompt (+ that one utterance). This is how we satisfy
"no conversation history" while still using LiveKit's excellent STT/TTS/turn
handling, barge-in, and WebRTC transport.

Run as a LiveKit Agents worker:
    python -m app.livekit_agent dev      # local dev
    python -m app.livekit_agent start    # production worker

Pin compatible versions in requirements.txt; the LiveKit Agents API evolves.
This targets livekit-agents ~1.0.x.
"""
from __future__ import annotations

from typing import AsyncIterator

from .factory import build_processor
from .logging_config import get_logger

logger = get_logger(__name__)


def _extract_last_user_text(chat_ctx) -> str:
    """Pull only the most recent user utterance out of LiveKit's chat context."""
    try:
        for item in reversed(chat_ctx.items):
            if getattr(item, "role", None) == "user":
                content = item.content
                if isinstance(content, list):
                    return " ".join(str(c) for c in content if isinstance(c, str)).strip()
                return str(content).strip()
    except Exception:  # pragma: no cover - defensive against API drift
        logger.exception("Could not parse chat_ctx; falling back to empty turn")
    return ""


def build_agent_components():
    """Construct STT, the routed LLM, and TTS from env. Imported lazily so the
    rest of the package (and unit tests) never needs the heavy LiveKit deps."""
    import os

    from livekit.agents import DEFAULT_API_CONNECT_OPTIONS
    from livekit.agents import llm as lk_llm
    from livekit.plugins import cartesia, deepgram, silero

    processor = build_processor()

    class RoutedLLM(lk_llm.LLM):
        """A stateless, regex-routed LLM node for the LiveKit pipeline."""

        def chat(
            self,
            *,
            chat_ctx,
            tools=None,
            conn_options=DEFAULT_API_CONNECT_OPTIONS,
            **kwargs,
        ):  # noqa: D401
            utterance = _extract_last_user_text(chat_ctx)
            logger.info("STT user said: %r", utterance)

            async def _token_source() -> AsyncIterator[str]:
                async for tok in processor.stream_reply(utterance):
                    yield tok

            return _RoutedStream(self, chat_ctx, conn_options, _token_source())

    class _RoutedStream(lk_llm.LLMStream):
        def __init__(self, llm_, chat_ctx, conn_options, source: AsyncIterator[str]):
            super().__init__(llm_, chat_ctx=chat_ctx, tools=[], conn_options=conn_options)
            self._source = source

        async def _run(self) -> None:
            import uuid

            request_id = str(uuid.uuid4())
            async for token in self._source:
                self._event_ch.send_nowait(
                    lk_llm.ChatChunk(
                        id=request_id,
                        delta=lk_llm.ChoiceDelta(role="assistant", content=token),
                    )
                )

    stt_model = os.getenv("STT_MODEL", "nova-3")
    tts_model = os.getenv("TTS_MODEL", "sonic-2")
    logger.info("Building agent components: STT=deepgram/%s TTS=cartesia/%s", stt_model, tts_model)
    stt = deepgram.STT(model=stt_model)
    tts = cartesia.TTS(model=tts_model)
    vad = silero.VAD.load()
    logger.info("Agent components ready (STT, RoutedLLM, TTS, VAD)")
    return stt, RoutedLLM(), tts, vad


def _attach_metrics_logging(session) -> None:
    """Log per-stage latency (STT, LLM, TTS) and the total per-turn response time.

    LiveKit emits a metrics event for each stage. We log each one, and correlate
    EOU+LLM+TTS by speech_id to report the user-perceived response latency
    (time from the caller finishing speaking to Sara starting to speak).
    """
    from livekit.agents import metrics as lk_metrics

    from .metrics import get_collector

    collector = get_collector()

    def num(x) -> float:
        return float(x) if isinstance(x, (int, float)) else 0.0

    turns: dict[str, dict[str, float]] = {}

    @session.on("metrics_collected")
    def _on_metrics(ev) -> None:  # noqa: D401
        m = ev.metrics
        if isinstance(m, lk_metrics.STTMetrics):
            collector.observe("stt_processing", num(m.duration))
            logger.info(
                "⏱ STT  processing=%.3fs audio=%.3fs", num(m.duration), num(m.audio_duration)
            )
        elif isinstance(m, lk_metrics.EOUMetrics):
            turns.setdefault(m.speech_id, {})["eou"] = num(m.end_of_utterance_delay)
            collector.observe("eou", num(m.end_of_utterance_delay))
            logger.info(
                "⏱ EOU  endpointing=%.3fs transcription_delay=%.3fs",
                num(m.end_of_utterance_delay),
                num(m.transcription_delay),
            )
        elif isinstance(m, lk_metrics.LLMMetrics):
            turns.setdefault(m.speech_id, {})["llm_ttft"] = num(m.ttft)
            logger.info(
                "⏱ LLM  ttft=%.3fs duration=%.3fs tokens=%s tps=%.1f",
                num(m.ttft),
                num(m.duration),
                m.total_tokens,
                num(m.tokens_per_second),
            )
        elif isinstance(m, lk_metrics.TTSMetrics):
            t = turns.setdefault(m.speech_id, {})
            t["tts_ttfb"] = num(m.ttfb)
            collector.observe("tts_ttfb", num(m.ttfb))
            logger.info(
                "⏱ TTS  ttfb=%.3fs duration=%.3fs audio=%.3fs",
                num(m.ttfb),
                num(m.duration),
                num(m.audio_duration),
            )
            eou, ttft, ttfb = t.get("eou", 0.0), t.get("llm_ttft", 0.0), t.get("tts_ttfb", 0.0)
            total_response = eou + ttft + ttfb
            collector.observe("total_response", total_response)
            logger.info(
                "⏱ TURN total response latency=%.3fs  (eou=%.3f + llm_ttft=%.3f + tts_ttfb=%.3f)",
                total_response,
                eou,
                ttft,
                ttfb,
            )
            turns.pop(m.speech_id, None)
            _log_aggregate()

    def _log_aggregate() -> None:
        snap = collector.snapshot()
        lat = snap["latency_seconds"]

        def avg(name: str) -> float:
            return lat.get(name, {}).get("avg", 0.0)

        logger.info(
            "📊 AGG turns=%d ok=%d fail=%d success_rate=%s | "
            "avg total=%.3fs llm_ttft=%.3fs tts_ttfb=%.3fs eou=%.3fs (n=%d)",
            snap["turns"],
            snap["success"],
            snap["failure"],
            snap["success_rate"],
            avg("total_response"),
            avg("llm_ttft"),
            avg("tts_ttfb"),
            avg("eou"),
            lat.get("total_response", {}).get("count", 0),
        )


async def entrypoint(ctx):
    """LiveKit worker entrypoint."""
    from livekit.agents import Agent, AgentSession, RoomOutputOptions

    logger.info("JOB received: room=%s — connecting...", getattr(ctx.room, "name", "?"))
    await ctx.connect()
    logger.info("Connected to room=%s", getattr(ctx.room, "name", "?"))

    stt, routed_llm, tts, vad = build_agent_components()

    session = AgentSession(stt=stt, llm=routed_llm, tts=tts, vad=vad)
    _attach_metrics_logging(session)
    # The agent's own instructions are intentionally minimal — all real prompting
    # is injected per-turn by RoutedLLM via the regex map.
    agent = Agent(instructions="You are Sara, a hospital receptionist.")

    # transcription_enabled publishes Sara's text to the room; the caller's STT
    # transcript is forwarded automatically. The React client renders both.
    await session.start(
        agent=agent,
        room=ctx.room,
        room_output_options=RoomOutputOptions(transcription_enabled=True),
    )
    logger.info("Session started; generating greeting...")

    # Sara greets FIRST, from the greeting system prompt only (no user input,
    # no history). We generate the line via our own stateless pipeline and speak
    # it with TTS, rather than session.generate_reply() — because RoutedLLM
    # routes on the last *user* turn, which doesn't exist yet at greeting time.
    processor = build_processor()
    try:
        greeting = (await processor.greeting()).strip()
    except Exception:
        logger.exception("Greeting generation failed; using a static fallback")
        greeting = ""
    if not greeting:
        greeting = "Hello! This is Sara from City Care Hospital. How can I help you today?"
    logger.info("Speaking greeting: %r", greeting)
    await session.say(greeting, allow_interruptions=True)
    logger.info("Greeting spoken; Sara is now listening.")


def main() -> None:
    from livekit.agents import WorkerOptions, cli

    from .logging_config import configure_logging

    configure_logging()  # sets up our "sara.*" loggers; LiveKit keeps its own
    logger.info("Starting Sara voice worker...")
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))


if __name__ == "__main__":
    main()
