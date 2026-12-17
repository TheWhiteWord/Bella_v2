"""Tests for chat_manager.stream_chat_response (prompt construction + pass-through)."""
import pytest

from mock_endpoint import CHAT_REQUESTS, CHAT_RESPONSE_TEXT

from src.llm.chat_manager import stream_chat_response

pytestmark = pytest.mark.asyncio

TAG_OPEN = chr(60) + "think"
TAG_CLOSE = chr(60) + "/think" + chr(62)


async def test_prompt_construction(mock_chat):
    deltas = [d async for d in stream_chat_response(
        user_input="what is up",
        history=["hi", "hello"],
        timeout=5.0,
    )]
    assert "".join(deltas) == CHAT_RESPONSE_TEXT
    assert len(CHAT_REQUESTS) == 1
    messages = CHAT_REQUESTS[0]["messages"]
    assert len(messages) == 4
    assert messages[0]["role"] == "system"
    assert messages[0]["content"].strip()  # the persona prompt is present
    assert messages[1] == {"role": "user", "content": "hi"}
    assert messages[2] == {"role": "assistant", "content": "hello"}
    assert messages[3] == {"role": "user", "content": "what is up"}


async def test_no_history_single_turn(mock_chat):
    _ = [d async for d in stream_chat_response(
        user_input="what is up", history=[], timeout=5.0)]
    messages = CHAT_REQUESTS[0]["messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert messages[1] == {"role": "user", "content": "what is up"}


async def test_model_resolution_default(mock_chat):
    _ = [d async for d in stream_chat_response("hi", [], timeout=5.0)]
    assert CHAT_REQUESTS[0]["model"] == "mock-chat"  # from BELLA_CHAT_MODEL


async def test_model_resolution_explicit(mock_chat):
    _ = [d async for d in stream_chat_response("hi", [], model="other-model", timeout=5.0)]
    assert CHAT_REQUESTS[0]["model"] == "other-model"


async def test_delta_passthrough(mock_chat):
    deltas = [d async for d in stream_chat_response("hi", [], timeout=5.0)]
    assert "".join(deltas) == CHAT_RESPONSE_TEXT
    assert len(deltas) >= 2


async def test_thinking_excluded(mock_chat, monkeypatch):
    tagged = TAG_OPEN + "reasoning away" + TAG_CLOSE + "The visible answer."
    monkeypatch.setattr("mock_endpoint.CHAT_RESPONSE_TEXT", tagged)
    deltas = [d async for d in stream_chat_response("hi", [], timeout=5.0)]
    assert "".join(deltas) == "The visible answer."


async def test_error_passthrough(mock_chat, monkeypatch):
    monkeypatch.setenv("BELLA_BASE_URL", "http://127.0.0.1:1/v1")
    with pytest.raises(Exception):
        _ = [d async for d in stream_chat_response("hi", [], timeout=5.0)]
