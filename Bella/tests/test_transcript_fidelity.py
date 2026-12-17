"""Transcript fidelity tests (binding principle 2: history records what
was HEARD, not what was generated).

The streaming consumer's history semantics: normal turns append the
raw accumulated text; interrupted turns append the chunks handed to
TTS (chunk granularity, no tags) and trace the unheard remainder.
Fake deltas + fake TTS, same patterns as test_barge_in_loop.py.
"""
import asyncio
import time

import pytest

from main import cancel_turn_task, speak_streaming_response
from src.utility import tracer as tracer_module
from src.utility.response_cleaner import clean_response_for_tts


class FakeTTS:
    def __init__(self):
        self.is_stopped = False
        self.chunks = []
        self.first_chunk_done = asyncio.Event()

    async def generate_speech(self, text, stream=False):
        if self.is_stopped:
            raise AssertionError("chunk handed to TTS after stop")
        self.chunks.append(text)
        self.first_chunk_done.set()

    def stop(self):
        self.is_stopped = True

    async def wait_until_done(self):
        return None


@pytest.fixture
def trace_events(monkeypatch):
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


def deltas_of(*parts, hold_after=None, release=None):
    """Async-delta factory; hold_after=k blocks AFTER part k is yielded."""
    async def gen():
        for i, part in enumerate(parts):
            if hold_after is not None and i == hold_after + 1:
                await release.wait()
            yield part
    return gen


async def run_turn(tts, deltas, history, epoch, my_epoch):
    return await speak_streaming_response(
        tts, deltas(),
        turn_started=time.perf_counter(),
        history=history,
        user_input="tell me something",
        is_active=lambda: epoch["current"] == my_epoch,
    )


class TestNormalTurn:
    @pytest.mark.asyncio
    async def test_history_entry_is_heard_text(self, trace_events):
        """Normal turn: the assistant entry is the HEARD text — markdown
        stripped (bold unwrapped), so the model never reads its own
        formatting habits back as examples."""
        tts = FakeTTS()
        history = []
        epoch = {"current": 1}
        deltas = deltas_of("**Bold** sentence one that is long enough "
                           "to be spoken aloud here. And plain sentence "
                           "two also long enough for the chunker.")
        response, completed = await run_turn(tts, deltas, history, epoch, 1)
        assert completed is True
        assert "**" not in history[1]  # heard text, not raw
        assert history[1].startswith("Bold sentence one")
        assert history[1] == clean_response_for_tts(response)
        assert len(history) == 2  # appended exactly once


class TestInterruptedTurn:
    @pytest.mark.asyncio
    async def test_heard_only_at_chunk_granularity(self, trace_events):
        tts = FakeTTS()
        history = []
        epoch = {"current": 1}
        release = asyncio.Event()  # never set: the turn holds mid-stream
        deltas = deltas_of(
            # One delta: sentence end mid-string (chunker emits the
            # first chunk), trailing fragment held for the next delta.
            "**Bold** first long sentence that gets spoken aloud "
            "before the user interrupts her story. And a second",
            " sentence that is never spoken.",
            hold_after=0, release=release,
        )
        turn = asyncio.create_task(run_turn(tts, deltas, history, epoch, 1))
        await asyncio.wait_for(tts.first_chunk_done.wait(), timeout=2.0)

        # The loop's interrupt sequence: epoch bump + stop + cancel.
        epoch["current"] += 1
        tts.stop()
        assert await cancel_turn_task(turn) is True

        # Heard-only: the cleaned chunk that was spoken — no markdown,
        # no remainder, no tags.
        assert history[0] == "tell me something"
        assert history[1] == tts.chunks[0]
        assert "**" not in history[1]
        assert "second" not in history[1]
        # The remainder is traced, never transcribed into history.
        remainders = [f for k, f in trace_events if k == "turn.remainder"]
        assert len(remainders) == 1
        assert "second" in remainders[0]["text"]

    @pytest.mark.asyncio
    async def test_interrupted_before_first_audio_empty_entry(self,
                                                              trace_events):
        tts = FakeTTS()
        history = []
        epoch = {"current": 1}
        release = asyncio.Event()  # never set: holds mid-generation
        deltas = deltas_of(
            "A single sentence that never completes because the user "
            "interrupts early",
            " and more text that never arrives",
            hold_after=0, release=release,
        )
        turn = asyncio.create_task(run_turn(tts, deltas, history, epoch, 1))
        await asyncio.sleep(0.05)

        # Interrupt during THINKING: epoch bump + stop + cancel.
        epoch["current"] += 1
        tts.stop()
        assert await cancel_turn_task(turn) is True

        assert tts.chunks == []  # nothing was ever handed to TTS
        # Empty-string assistant entry: alternation (index parity)
        # must not shift for the NEXT turn.
        assert history == ["tell me something", ""]
        formatted = []
        for i, entry in enumerate(["u1", history[1], "u2"]):
            formatted.append("user" if i % 2 == 0 else "assistant")
        assert formatted == ["user", "assistant", "user"]
        # The never-heard text is the traced remainder.
        remainders = [f for k, f in trace_events if k == "turn.remainder"]
        assert len(remainders) == 1

    @pytest.mark.asyncio
    async def test_no_double_append_on_interrupt_path(self, trace_events):
        tts = FakeTTS()
        history = []
        epoch = {"current": 1}
        release = asyncio.Event()
        deltas = deltas_of("First long sentence gets spoken fully "
                           "before the interrupt. And trailing text",
                           hold_after=0, release=release)
        turn = asyncio.create_task(run_turn(tts, deltas, history, epoch, 1))
        await asyncio.wait_for(tts.first_chunk_done.wait(), timeout=2.0)
        epoch["current"] += 1
        tts.stop()
        release.set()
        await asyncio.wait_for(turn, timeout=2.0)
        # Exactly one user + one assistant entry, interrupt included.
        assert len(history) == 2


class TestCleanedToNothing:
    @pytest.mark.asyncio
    async def test_unspeakable_chunk_not_in_spoken(self, trace_events):
        tts = FakeTTS()
        history = []
        epoch = {"current": 1}
        # First segment: roleplay-only (>= 35 chars so the chunker
        # emits it alone), which clean_response_for_tts empties.
        deltas = deltas_of("*she smiles very warmly and waves her hand "
                           "in greeting*. And then a plain sentence that "
                           "is long enough to be spoken aloud here.")
        response, completed = await run_turn(tts, deltas, history, epoch, 1)
        # The roleplay-only chunk's words never reached TTS, and the
        # turn kept consuming (the bare "." the cleaner leaves is
        # pre-existing cleaner behavior, not this feature's).
        assert all("smiles" not in c and "greeting" not in c
                   for c in tts.chunks)
        assert completed is True
        # Normal end records the HEARD text: the roleplay action never
        # reaches the model's context either.
        assert "smiles" not in history[1]
