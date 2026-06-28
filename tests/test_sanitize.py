"""Sanitizer: strip leaked chat-template tokens and wrapping quotes."""
from __future__ import annotations

import pytest

from app.sanitize import clean_text, sanitize_stream


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("<|start_header_id|>assistant<|end_header_id|>\n\nHello", "Hello"),
        ('"Hello there"', "Hello there"),
        ("'Hi'", "Hi"),
        ("  Hello  ", "Hello"),
        ("Plain reply", "Plain reply"),
        ("Sara said <|eot_id|> done", "Sara said  done"),
    ],
)
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


async def _gen(chunks):
    for c in chunks:
        yield c


@pytest.mark.asyncio
async def test_sanitize_stream_removes_whole_token():
    out = "".join([c async for c in sanitize_stream(_gen(["<|eot_id|>", "Hi ", "there"]))])
    assert out == "Hi there"


@pytest.mark.asyncio
async def test_sanitize_stream_token_split_across_chunks():
    # The special token is split across chunk boundaries; must still be removed.
    chunks = ["He", "llo<|", "start_", "header_id|>", " world"]
    out = "".join([c async for c in sanitize_stream(_gen(chunks))])
    assert out == "Hello world"


@pytest.mark.asyncio
async def test_sanitize_stream_keeps_legit_text():
    out = "".join([c async for c in sanitize_stream(_gen(["a < b ", "and c"]))])
    assert out == "a < b and c"
