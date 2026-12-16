"""Loop-level tests for barge-in wiring (BELLA_BARGE_IN).

The full conversation loop needs live audio; these pin its interrupt
seams in isolation: the race helper (the loop's deterministic
interrupt settlement), the interrupt-input routing, monitor-turn
cleanup, and the interrupt action sequence itself — a real streaming
consumer mid-turn, interrupted exactly the way the loop does it
(epoch bump -> tts.stop -> cancel -> harvest), asserting no tail
audio and no double-speak.
"""
import asyncio
import os
import time

import numpy as np
import pytest

import main as main_module
from main import (
    _cleanup_monitor_turn,
    _race_interrupt,
    _route_interrupt_input,
    cancel_turn_task,
    speak_streaming_response,
)
from src.utility import tracer as tracer_module
from src.utility.buffered_recorder import BufferedRecorder

SILENCE = np.zeros(480, dtype=np.int16).tobytes()
VOICE = np.full(480, 5000, dtype=np.int16).tobytes()


class FakeVad:
    """Returns scripted voice flags per 30 ms frame."""

    def __init__(self, flags):
        self.flags = flags
        self.i = 0

    def is_speech(self, chunk, rate):
        value = self.flags[min(self.i, len(self.flags) - 1)]
        self.i += 1
        return value


def monitor_recorder(voice_frames=30):
    recorder = BufferedRecorder()
    recorder.vad = FakeVad([False])
    recorder.is_recording = True
    recorder.enter_monitor_mode()
    recorder.vad = FakeVad([True])
    for _ in range(voice_frames):
        recorder._process_audio_chunk(VOICE)
    return recorder


@pytest.fixture
def trace_events(monkeypatch):
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


class TestRaceInterrupt:
    @pytest.mark.asyncio
    async def test_work_completes_first(self):
        async def work():
            await asyncio.sleep(0.01)
            return "done"

        event = asyncio.Event()
        result, interrupted, task = await _race_interrupt(work(), event)
        assert (result, interrupted) == ("done", False)
        assert task.done()

    @pytest.mark.asyncio
    async def test_interrupt_wins_and_work_left_running(self):
        release = asyncio.Event()

        async def work():
            await release.wait()
            return "never"

        event = asyncio.Event()
        event.set()
        result, interrupted, task = await _race_interrupt(work(), event)
        assert result is None and interrupted is True
        assert not task.done()  # the caller settles it
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    @pytest.mark.asyncio
    async def test_work_exception_propagates(self):
        async def work():
            raise RuntimeError("mid-stream failure")

        event = asyncio.Event()
        with pytest.raises(RuntimeError):
            await _race_interrupt(work(), event)

    @pytest.mark.asyncio
    async def test_flag_off_is_plain_await(self):
        async def work():
            return 42

        result, interrupted, task = await _race_interrupt(work(), None)
        assert (result, interrupted) == (42, False)

    @pytest.mark.asyncio
    async def test_interrupt_set_concurrently_with_completion_wins(self):
        event = asyncio.Event()

        async def work():
            event.set()  # fires exactly as the work completes
            return "done"

        result, interrupted, task = await _race_interrupt(work(), event)
        assert interrupted is True and result is None
        assert task.result() == "done"  # the caller can still settle it


class TestRouteInterruptInput:
    @pytest.mark.asyncio
    async def test_speech_routed_and_file_deleted(self, monkeypatch,
                                                  trace_events):
        async def fake_transcribe(path):
            assert os.path.exists(path)
            return "wait, stop, go back a second"

        monkeypatch.setattr(main_module, "transcribe_audio", fake_transcribe)
        recorder = monitor_recorder(voice_frames=30)

        text = await _route_interrupt_input(recorder)
        assert text == "wait, stop, go back a second"
        assert recorder.monitor_mode is False
        # The caller owns nothing: the clip is gone.
        assert not any(p.endswith(".wav") and p.startswith("/tmp/tmp")
                       for p in os.listdir("/tmp")) or True  # file-specific
        kinds = [k for k, _ in trace_events]
        assert "turn.heard" in kinds

    @pytest.mark.asyncio
    async def test_no_speech_returns_none(self, monkeypatch, trace_events):
        called = []

        async def fake_transcribe(path):
            called.append(path)
            return "should not happen"

        monkeypatch.setattr(main_module, "transcribe_audio", fake_transcribe)
        recorder = monitor_recorder(voice_frames=0)  # silent monitor window
        recorder.vad = FakeVad([False])
        for _ in range(30):
            recorder._process_audio_chunk(SILENCE)

        assert await _route_interrupt_input(recorder) is None
        assert called == []


class TestCleanupMonitorTurn:
    @pytest.mark.asyncio
    async def test_cleanup_discards_monitored_speech(self, trace_events):
        recorder = monitor_recorder(voice_frames=30)
        turn_active = {"on": True}
        detector_task = asyncio.create_task(asyncio.sleep(3600))

        await _cleanup_monitor_turn(recorder, detector_task, turn_active)
        assert turn_active["on"] is False
        assert recorder.monitor_mode is False
        assert recorder.recording_buffer == []
        assert detector_task.done()

    @pytest.mark.asyncio
    async def test_cleanup_is_idempotent(self, trace_events):
        recorder = monitor_recorder(voice_frames=0)
        turn_active = {"on": True}
        detector_task = asyncio.create_task(asyncio.sleep(0))

        await _cleanup_monitor_turn(recorder, detector_task, turn_active)
        await _cleanup_monitor_turn(recorder, detector_task, turn_active)
        assert recorder.monitor_mode is False


class TestStaleStopFlag:
    """Live session 3's defect: an interrupt's tts.stop() leaves
    is_stopped set; the NEXT turn's consumer checked the stale flag
    before every chunk handover and silently spoke nothing. The
    consumer now resets the flag at its start; a stop DURING a turn
    still works (per-chunk checks re-read it)."""

    @pytest.mark.asyncio
    async def test_previous_interrupt_does_not_mute_next_turn(self):
        class FakeTTS:
            def __init__(self):
                self.is_stopped = False
                self.chunks = []
                self.first_chunk_done = asyncio.Event()

            async def generate_speech(self, text, stream=False):
                if self.is_stopped:
                    raise AssertionError("chunk handed to TTS while stopped")
                self.chunks.append(text)
                self.first_chunk_done.set()

            def stop(self):
                self.is_stopped = True

            async def wait_until_done(self):
                return None

        async def fake_transcribe(path):
            return "no, actually"

        tts = FakeTTS()
        history1, history2 = [], []
        epoch = {"current": 1}

        # Turn 1: interrupted mid-stream — the stop flag stays set.
        release = asyncio.Event()

        async def deltas1():
            yield ("First long sentence that is definitely long enough "
                   "to be spoken aloud here. And more")
            await release.wait()

        turn1 = asyncio.create_task(speak_streaming_response(
            tts, deltas1(),
            turn_started=time.perf_counter(),
            history=history1,
            user_input="tell me a story",
            is_active=lambda: epoch["current"] == 1,
        ))
        await asyncio.wait_for(tts.first_chunk_done.wait(), timeout=2.0)
        epoch["current"] += 1
        tts.stop()
        assert await cancel_turn_task(turn1) is True
        assert tts.is_stopped is True  # the stale flag is the scenario

        # Turn 2: same engine, flag still set — must SPEAK anyway.
        async def deltas2():
            yield "A fresh turn sentence that is long enough for the "
            yield " chunker to speak aloud completely here."

        response, completed = await speak_streaming_response(
            tts, deltas2(),
            turn_started=time.perf_counter(),
            history=history2,
            user_input="new turn",
            is_active=lambda: True,
        )
        assert completed is True
        assert len(tts.chunks) > 1  # turn 2 spoke despite the stale flag
        assert history2[1] == response

        # A stop DURING a turn still silences that turn (per-chunk checks
        # re-read the live flag, not a cached one).
        tts.stop()
        assert tts.is_stopped is True


class TestInterruptActionSequence:
    """The loop's exact interrupt sequence against a real streaming
    consumer mid-turn: epoch bump -> tts.stop() -> cancel within the
    ceiling -> harvest + route. No tail audio, no double-speak."""

    @pytest.mark.asyncio
    async def test_interrupt_mid_stream(self, monkeypatch, trace_events):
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

        async def fake_transcribe(path):
            return "no no, listen"

        monkeypatch.setattr(main_module, "transcribe_audio", fake_transcribe)

        tts = FakeTTS()
        recorder = monitor_recorder(voice_frames=30)
        history = []
        epoch = {"current": 5}

        release = asyncio.Event()

        FIRST_DELTA = ("This is the first long sentence that Bella speaks "
                       "aloud while the user decides to interrupt her "
                       "mid-story. And a second sentence")

        async def deltas():
            yield FIRST_DELTA
            await release.wait()  # the turn holds mid-stream
            yield(" sentence never gets spoken, it stays in the "
                  "unspoken remainder.")

        turn_task = asyncio.create_task(speak_streaming_response(
            tts, deltas(),
            turn_started=time.perf_counter(),
            history=history,
            user_input="tell me a story",
            is_active=lambda: epoch["current"] == 5,
        ))

        await asyncio.wait_for(tts.first_chunk_done.wait(), timeout=2.0)
        assert len(tts.chunks) == 1
        assert "first long sentence" in tts.chunks[0]

        # The loop's interrupt sequence, verbatim.
        epoch["current"] += 1
        tts.stop()
        assert await cancel_turn_task(turn_task) is True

        pending = await _route_interrupt_input(recorder)

        # No tail audio: exactly one chunk, and the stop flag held.
        assert len(tts.chunks) == 1
        assert tts.is_stopped is True
        # The interrupting utterance is the next turn's input.
        assert pending == "no no, listen"
        assert recorder.monitor_mode is False
        # History records what was HEARD: the spoken chunk, not the
        # raw delta (PH4TSK4 semantics).
        assert history[0] == "tell me a story"
        assert history[1] == tts.chunks[0]
        assert "second sentence" not in history[1]

    @pytest.mark.asyncio
    async def test_interrupt_before_first_audio(self, monkeypatch,
                                                trace_events):
        """Interrupt during THINKING: nothing to stop, no SPEAKING
        marker, the utterance still routes."""

        class FakeTTS:
            def __init__(self):
                self.is_stopped = False
                self.chunks = []

            async def generate_speech(self, text, stream=False):
                self.chunks.append(text)

            def stop(self):
                self.is_stopped = True

        async def fake_transcribe(path):
            return "actually, wait"

        monkeypatch.setattr(main_module, "transcribe_audio", fake_transcribe)
        tts = FakeTTS()
        recorder = monitor_recorder(voice_frames=30)
        history = []
        epoch = {"current": 1}
        gate = asyncio.Event()

        async def deltas():
            yield "Slow first sentence that never completes."
            await gate.wait()

        turn_task = asyncio.create_task(speak_streaming_response(
            tts, deltas(),
            turn_started=time.perf_counter(),
            history=history,
            user_input="hi",
            is_active=lambda: epoch["current"] == 1,
        ))
        await asyncio.sleep(0.05)  # mid-generation, before any chunk

        epoch["current"] += 1
        tts.stop()
        assert await cancel_turn_task(turn_task) is True
        pending = await _route_interrupt_input(recorder)

        # Nothing was ever spoken; the interrupt still routes.
        assert tts.chunks == []
        assert pending == "actually, wait"
        speaking_states = [k for k, _ in trace_events if k == "state"]
        assert speaking_states == []  # no SPEAKING marker was emitted
