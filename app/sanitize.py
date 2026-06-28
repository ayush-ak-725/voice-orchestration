"""Output sanitization.

Small/quantized models (e.g. llama3.2:1b) sometimes leak chat-template special
tokens — including a full header block like
`<|start_header_id|>assistant<|end_header_id|>` (note the role word *between*
the tokens) — or wrap replies in quotes. That text would be spoken verbatim by
TTS, so we strip it. Kept streaming-friendly: anything from the first `<` is
held back until it either resolves into a removable token/block or the stream
ends (speech output rarely contains a literal '<', so this costs nothing real).
"""
from __future__ import annotations

import re
from typing import AsyncIterator

# A full header block, role word and all: <|start_header_id|>assistant<|end_header_id|>
_HEADER = re.compile(r"<\|start_header_id\|>.*?<\|end_header_id\|>", re.DOTALL)
# Any standalone special token, e.g. <|eot_id|>.
_SPECIAL = re.compile(r"<\|[^|>]*\|>")


def _strip_tokens(text: str) -> str:
    return _SPECIAL.sub("", _HEADER.sub("", text))


def clean_text(text: str) -> str:
    """Clean a fully-collected string (greeting / non-streaming reply)."""
    text = _strip_tokens(text).strip()
    # Drop a single pair of wrapping quotes the model sometimes adds.
    if len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
        text = text[1:-1].strip()
    return text


async def sanitize_stream(stream: AsyncIterator[str]) -> AsyncIterator[str]:
    """Strip leaked tokens/blocks from a token stream without buffering it all."""
    buf = ""
    async for chunk in stream:
        buf = _HEADER.sub("", buf + chunk)  # collapse any complete header blocks
        cut = buf.find("<")  # hold back from the first '<' (possible token start)
        if cut == -1:
            emit, buf = buf, ""
        else:
            emit, buf = buf[:cut], buf[cut:]
        if emit:
            yield emit
    tail = _strip_tokens(buf)
    if tail:
        yield tail
