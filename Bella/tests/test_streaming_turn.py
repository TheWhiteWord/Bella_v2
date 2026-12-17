"""Tests for the streaming turn consumer (main.speak_streaming_response)."""
import asyncio
import json

import pytest

import main as main_module
from main import speak_streaming_response
from src.inference.remote_tts import split_text_into_chunks

pytestmark = pytest.mark.asyncio

LONG_A = "This is the first sentence and it is comfortably long enough alone."
LONG_B = "And here comes a second sentence that is also above the threshold."
FULL_TEXT = LONG_A + " " + LONG_B


class FakeTTS:
    """Records what would be spoken; is_stopped settable by the test."""

    def __init__(self):
        self.spoken = []
        self.is_stopped = False
        self.on_spoken = None  # optional test hook: called per generate_speech

    async def generate_speech(self, text, stream=True):
        self.spoken.append(text)
        if self.on_spoken:
            self.on_spoken(text)


async def gen(*pieces):
    for piece in pieces:
        yield piece


async def gen_slow_forever():
    # Trailing space: the sentence boundary is accepted mid-pending, so the
    # first chunk is spoken while the generator then waits forever.
    yield LONG_A + " "
    await asyncio.sleep(3600)


async def gen_error_after(*pieces):
    for piece in pieces:
        yield piece
    raise RuntimeError("endpoint exploded mid-stream")


@pytest.fixture()
def trace_file(tmp_path, monkeypatch):
    path = str(tmp_path / "trace.jsonl")
    monkeypatch.setattr(main_module.tracer, "path", path)
    monkeypatch.setattr(main_module.tracer, "enabled", True)
    open(path, "w").close()
    return path


def read_events(path):
    return [json.loads(line) for line in open(path).read().splitlines() if line.strip()]


async def consume(tts, deltas, history=None, is_active=None, turn_started=123.0,
                  user_input="what is up"):
    history = [] if history is None else history
    is_active = (lambda: True) if is_active is None else is_active
    text, completed = await speak_streaming_response(
        tts, deltas, turn_started=turn_started, history=history,
        user_input=user_input, is_active=is_active,
    )
    return text, completed, history


async def test_consumer_speaks_chunks_in_order(trace_file):
    tts = FakeTTS()
    text, completed, history = await consume(tts, gen(FULL_TEXT[:40], FULL_TEXT[40:]))
    assert completed is True
    assert text == FULL_TEXT
    # Chunks spoken as completed sentences, in order
    assert tts.spoken == split_text_into_chunks(FULL_TEXT)
    assert history == ["what is up", FULL_TEXT]


async def test_consumer_trace_events(trace_file):
    tts = FakeTTS()
    await consume(tts, gen(FULL_TEXT))
    events = read_events(trace_file)
    kinds = [e["kind"] for e in events]
    # First delta marks the turn's first token (end-of-speech -> first delta)
    assert kinds[0] == "chat.first_token"
    # SPEAKING is emitted lazily on the first chunk handed to TTS
    speaking_at = kinds.index("state")
    assert events[speaking_at]["state"] == "SPEAKING"
    assert "chat.chunk" in kinds[speaking_at + 1:]
    assert kinds[-1] == "stream.complete" and events[-1]["complete"] is True
    chunk_events = [e for e in events if e["kind"] == "chat.chunk"]
    assert [e["index"] for e in chunk_events] == list(range(len(chunk_events)))
    assert chunk_events[0]["text"] == tts.spoken[0][:80]


async def test_consumer_lazy_speaking_state(trace_file):
    tts = FakeTTS()
    # Empty stream: no chunk is ever handed to TTS, so no SPEAKING
    await consume(tts, gen())
    assert tts.spoken == []
    assert "state" not in [e["kind"] for e in read_events(trace_file)]


async def test_consumer_cleans_chunks(trace_file):
    tts = FakeTTS()
    text = (
        "First sentence is long enough to be a chunk on its own, ok then. "
        "*waves both hands around excitedly for a while*"
    )
    _, completed, _ = await consume(tts, gen(text))
    assert completed is True
    assert len(tts.spoken) == 1  # the asterisk chunk cleans to empty, skipped
    assert "*" not in tts.spoken[0]
    assert "*" in text  # raw accumulation keeps the asterisks (history is raw)


async def test_consumer_mid_stream_error_speaks_what_arrived(trace_file):
    tts = FakeTTS()
    text, completed, history = await consume(
        tts, gen_error_after(LONG_A + " ", LONG_B[:30]))
    assert completed is False
    # The first sentence was already spoken before the error
    assert tts.spoken == [LONG_A]
    assert text == LONG_A + " " + LONG_B[:30]
    assert history == ["what is up", LONG_A + " " + LONG_B[:30]]
    events = read_events(trace_file)
    assert events[-1]["kind"] == "stream.complete" and events[-1]["complete"] is False


async def test_consumer_stops_on_is_stopped(trace_file):
    tts = FakeTTS()
    tts.on_spoken = lambda _text: setattr(tts, "is_stopped", True)
    text, completed, history = await consume(tts, gen(FULL_TEXT))
    assert completed is False
    assert len(tts.spoken) == 1  # first chunk spoken, then flag stops consuming
    assert history == ["what is up", FULL_TEXT]  # raw accumulation continues
    events = read_events(trace_file)
    assert events[-1]["kind"] == "stream.complete" and events[-1]["complete"] is False


async def test_consumer_stops_on_stale_epoch(trace_file):
    tts = FakeTTS()
    active = {"value": True}
    tts.on_spoken = lambda _text: active.update(value=False)
    text, completed, _ = await consume(
        tts, gen(FULL_TEXT), is_active=lambda: active["value"])
    assert completed is False
    assert len(tts.spoken) == 1  # double-speak guard: stale chunks discarded


async def test_consumer_cancel_discards_pending_appends_history_once(trace_file):
    tts = FakeTTS()
    history = []
    task = asyncio.ensure_future(speak_streaming_response(
        tts, gen_slow_forever(), turn_started=123.0, history=history,
        user_input="interrupt me", is_active=lambda: True))
    # Let the first chunk be spoken, then cancel mid-wait.
    while not tts.spoken:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5.0)  # generous ceiling, no hang
    assert tts.spoken == [LONG_A]  # pending discarded, never flushed
    # History records the heard text: the raw delta's trailing space is
    # cleaned away with the markdown stripping.
    assert history == ["interrupt me", LONG_A]  # appended exactly once
    events = read_events(trace_file)
    complete = [e for e in events if e["kind"] == "stream.complete"]
    assert len(complete) == 1 and complete[0]["complete"] is False


async def test_consumer_empty_stream(trace_file):
    tts = FakeTTS()
    text, completed, history = await consume(tts, gen())
    assert (text, completed) == ("", True)
    assert tts.spoken == []
    assert history == ["what is up", ""]


# ----------------------------------------------------------------------
# Loop integration: cancel_turn_task + end-to-end paths
# ----------------------------------------------------------------------

from main import cancel_turn_task  # noqa: E402
from src.llm.chat_manager import generate_chat_response, stream_chat_response  # noqa: E402


async def test_cancel_turn_task_already_done():
    task = asyncio.ensure_future(asyncio.sleep(0))
    await task
    assert await cancel_turn_task(task) is True


async def test_cancel_turn_task_cancels_within_ceiling():
    async def slow_turn():
        await asyncio.sleep(3600)

    task = asyncio.ensure_future(slow_turn())
    await asyncio.sleep(0.01)
    started = asyncio.get_event_loop().time()
    assert await cancel_turn_task(task, ceiling=5.0) is True
    assert asyncio.get_event_loop().time() - started < 1.0


async def test_cancel_turn_task_stuck_task_returns_false():
    async def stubborn_turn():
        # Absorbs the first cancellation (shielded work), then idles.
        try:
            await asyncio.shield(asyncio.sleep(5))
        except asyncio.CancelledError:
            await asyncio.sleep(2)

    task = asyncio.ensure_future(stubborn_turn())
    await asyncio.sleep(0.01)
    started = asyncio.get_event_loop().time()
    assert await cancel_turn_task(task, ceiling=0.1) is False
    assert asyncio.get_event_loop().time() - started < 1.0
    # Cleanup: a second cancel lands on the plain sleep
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5.0)


@pytest.fixture()
def mock_chat(monkeypatch):
    from mock_endpoint import CHAT_REQUESTS, MockEndpoint

    CHAT_REQUESTS.clear()
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_BASE_URL", server.base_url)
    monkeypatch.setenv("BELLA_CHAT_MODEL", "mock-chat")
    yield server
    server.stop()


async def test_e2e_streaming_turn_on(mock_chat, monkeypatch, trace_file):
    import mock_endpoint
    from src.inference.remote_tts import split_text_into_chunks as batch_split

    text = (
        "This is the first sentence and it is comfortably long enough alone. "
        "And here comes a second sentence that is also above the threshold."
    )
    monkeypatch.setattr(mock_endpoint, "CHAT_RESPONSE_TEXT", text)
    tts = FakeTTS()
    history = []
    response, completed = await speak_streaming_response(
        tts,
        stream_chat_response(user_input="hello there", history=[], timeout=10.0),
        turn_started=123.0,
        history=history,
        user_input="hello there",
        is_active=lambda: True,
    )
    assert completed is True
    assert response == text
    assert tts.spoken == batch_split(text)
    assert history == ["hello there", text]
    events = read_events(trace_file)
    kinds = [e["kind"] for e in events]
    assert kinds[0] == "chat.first_token"
    assert kinds[-1] == "stream.complete" and events[-1]["complete"] is True


async def test_e2e_non_streaming_chat_off_path(mock_chat):
    # The flag-OFF loop path runs on generate_chat_response: verify the
    # non-streaming chat layer still returns the full response intact.
    response = await generate_chat_response(
        user_input="hello there", history=[], timeout=10.0)
    from mock_endpoint import CHAT_RESPONSE_TEXT
    assert response == CHAT_RESPONSE_TEXT
