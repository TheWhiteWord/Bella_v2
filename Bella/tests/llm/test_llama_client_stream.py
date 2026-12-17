"""Tests for the streaming chat layer: ThinkStripFilter + generate_stream."""
import asyncio

import pytest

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
# _chat_sampling: effort / budget / sampling-row resolution
# ----------------------------------------------------------------------

def test_sampling_thinking_off_default(monkeypatch):
    from src.llm import llama_client

    monkeypatch.delenv("BELLA_CHAT_EFFORT", raising=False)
    monkeypatch.delenv("BELLA_CHAT_REASONING_BUDGET", raising=False)
    sampling, thinking_on = llama_client._chat_sampling()
    assert thinking_on is False
    assert sampling["reasoning_effort"] == "none"
    assert "reasoning_budget_tokens" not in sampling


def test_sampling_budget_only_applies_when_thinking_on(monkeypatch):
    from src.llm import llama_client

    # thinking on + budget: the budget travels
    monkeypatch.setenv("BELLA_CHAT_EFFORT", "")
    monkeypatch.setenv("BELLA_CHAT_REASONING_BUDGET", "64")
    sampling, thinking_on = llama_client._chat_sampling()
    assert thinking_on is True
    assert "reasoning_effort" not in sampling
    assert sampling["reasoning_budget_tokens"] == 64

    # thinking off: the effort off-switch wins, budget is not sent
    monkeypatch.setenv("BELLA_CHAT_EFFORT", "none")
    sampling, thinking_on = llama_client._chat_sampling()
    assert thinking_on is False
    assert sampling["reasoning_effort"] == "none"
    assert "reasoning_budget_tokens" not in sampling


def test_sampling_base_fields_constant(monkeypatch):
    from src.llm import llama_client

    monkeypatch.setenv("BELLA_CHAT_EFFORT", "none")
    sampling, _ = llama_client._chat_sampling()
    assert sampling["top_k"] == 20
    assert sampling["min_p"] == 0.0
    assert sampling["repeat_penalty"] == 1.0


# ----------------------------------------------------------------------
# generate_stream against the mock endpoint
# ----------------------------------------------------------------------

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
