"""Tests for the streaming chat layer: ThinkStripFilter + generate_stream."""
import asyncio

import pytest

from mock_endpoint import MockEndpoint

from src.llm.llama_client import ThinkStripFilter, generate_stream

# ----------------------------------------------------------------------
# ThinkStripFilter (pure unit tests)
# ----------------------------------------------------------------------

VISIBLE = "Hello there, this is the visible answer for you today."
THINKING = "Let me reason internally about the question first."


def tagged():
    """A thinking-model response: reasoning first, visible text after."""
    return "<think" + THINKING + "</think" + ">" + VISIBLE


def _feed_all(filter_, pieces):
    return "".join(filter_.feed(p) for p in pieces)


def test_filter_whole_string_delta():
    f = ThinkStripFilter()
    assert f.feed(tagged()) == VISIBLE
    assert f.flush() == ""


def test_filter_one_char_deltas():
    f = ThinkStripFilter()
    text = tagged()
    assert _feed_all(f, (text[i] for i in range(len(text)))) == VISIBLE


def test_filter_tag_split_at_every_boundary():
    text = "A<think" + THINKING + "</think>B"
    for cut in range(1, len(text)):
        f = ThinkStripFilter()
        assert _feed_all(f, (text[:cut], text[cut:])) == "AB", f"cut={cut}"


def test_filter_close_tag_split_across_deltas():
    f = ThinkStripFilter()
    assert _feed_all(f, ("a<think>b</thi", "nk>c")) == "ac"


def test_filter_text_around_block_preserved():
    f = ThinkStripFilter()
    out = _feed_all(f, ("Before. ", "<think", THINKING, "</think", ">", " After."))
    assert out == "Before.  After."


def test_filter_no_block_passthrough():
    f = ThinkStripFilter()
    assert f.feed("plain text with a 3.5 decimal") == "plain text with a 3.5 decimal"


def test_filter_unclosed_block_never_yields():
    f = ThinkStripFilter()
    assert f.feed("<think" + THINKING) == ""
    assert f.flush() == ""


def test_filter_partial_open_tag_held_then_released():
    f = ThinkStripFilter()
    assert f.feed("5 <") == "5 "
    assert f.feed(" 7") == "< 7"


def test_filter_flush_discards_partial_tag():
    f = ThinkStripFilter()
    assert f.feed("ends with <thi") == "ends with "
    assert f.flush() == ""


# ----------------------------------------------------------------------
# generate_stream against the mock endpoint
# ----------------------------------------------------------------------

@pytest.fixture()
def mock_chat(monkeypatch):
    """A running mock endpoint wired into the endpoint configuration."""
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_BASE_URL", server.base_url)
    monkeypatch.setenv("BELLA_CHAT_MODEL", "mock-chat")
    yield server
    server.stop()


@pytest.mark.asyncio
async def test_stream_assembles_visible_text(mock_chat, monkeypatch):
    from mock_endpoint import CHAT_RESPONSE_TEXT

    monkeypatch.setattr("mock_endpoint.CHAT_RESPONSE_TEXT", CHAT_RESPONSE_TEXT)
    deltas = [d async for d in generate_stream(prompt="hi", timeout=5.0)]
    assert "".join(deltas) == CHAT_RESPONSE_TEXT
    assert len(deltas) >= 2  # small deltas, not one block


@pytest.mark.asyncio
async def test_stream_excludes_thinking(mock_chat, monkeypatch):
    monkeypatch.setattr("mock_endpoint.CHAT_RESPONSE_TEXT", tagged())
    deltas = [d async for d in generate_stream(prompt="hi", timeout=5.0)]
    joined = "".join(deltas)
    assert joined == VISIBLE
    assert THINKING not in joined
    assert "<thi" not in joined


@pytest.mark.asyncio
async def test_stream_unreachable_endpoint_raises(mock_chat, monkeypatch):
    monkeypatch.setenv("BELLA_BASE_URL", "http://127.0.0.1:1/v1")
    gen = generate_stream(prompt="hi", timeout=5.0)
    with pytest.raises(Exception):
        await gen.__anext__()


@pytest.mark.asyncio
async def test_stream_cancel_terminates_without_hang(mock_chat):
    async def consume():
        return [d async for d in generate_stream(prompt="hi", timeout=5.0)]

    task = asyncio.ensure_future(consume())
    await asyncio.sleep(0.01)
    task.cancel()
    try:
        await asyncio.wait_for(task, 2.0)
    except asyncio.CancelledError:
        pass
    assert task.cancelled() or task.done()
