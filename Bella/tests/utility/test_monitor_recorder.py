"""Tests for the recorder's monitor mode (stage 1, BELLA_BARGE_IN).

Synthetic frames + FakeVad, same patterns as test_buffered_recorder.py
and test_eou_recorder.py. No live audio, no endpoint: the detector that
consumes these windows is PH4TSK2's; these pin the RECORDER's side —
suppression, bounded buffer, snapshot, the interrupt-clip harvest, and
the promote path (session 4: interrupt speech becomes the live turn
instead of being harvested mid-sentence).
"""
import time
import wave

import numpy as np
import pytest

from src.utility import tracer as tracer_module
from src.utility.buffered_recorder import BufferedRecorder

from .test_buffered_recorder import FakeVad
from .test_eou_recorder import FakeDecider

SILENCE = np.zeros(480, dtype=np.int16).tobytes()
VOICE = np.full(480, 5000, dtype=np.int16).tobytes()
FRAME_MS = 30


def monitor_recorder():
    """A recorder in monitor mode, capturing (no parec needed)."""
    recorder = BufferedRecorder()
    recorder.vad = FakeVad([False])
    recorder.is_recording = True
    recorder.enter_monitor_mode()
    return recorder


def feed(recorder, n_silence=0, n_voice=0):
    recorder.vad = FakeVad([False])
    for _ in range(n_silence):
        recorder._process_audio_chunk(SILENCE)
    recorder.vad = FakeVad([True])
    for _ in range(n_voice):
        recorder._process_audio_chunk(VOICE)


def clip_duration(path):
    with wave.open(path, "rb") as wf:
        return wf.getnframes() / wf.getframerate()


@pytest.fixture
def trace_events(monkeypatch):
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


class TestSuppression:
    def test_monitor_captures_without_turn_pipeline(self):
        recorder = monitor_recorder()
        # 20 voice + 60 silence frames: enough voice to debounce and
        # enough silence to trip every threshold in normal mode.
        feed(recorder, n_voice=20)
        feed(recorder, n_silence=60)
        assert len(recorder.recording_buffer) == 80
        assert recorder.voice_detected is False
        assert recorder.should_stop is False
        assert recorder._eou_candidate is False
        assert recorder.silence_start_time is None

    def test_monitor_never_calls_eou_decider(self, monkeypatch):
        decider = FakeDecider()
        recorder = monitor_recorder()
        recorder.turn_end_decider = decider
        feed(recorder, n_voice=20)
        feed(recorder, n_silence=60)
        assert decider.calls == []

    def test_speech_boundaries_tracked_in_monitor(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=10)
        assert recorder.speech_start_idx is None
        feed(recorder, n_voice=5)
        assert recorder.speech_start_idx is not None
        assert recorder.last_voice_idx == 14  # voice frames 10-14
        assert recorder.last_voice_idx >= recorder.speech_start_idx


class TestBoundedBuffer:
    def test_buffer_trimmed_to_bound(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=300)  # 9 s
        max_frames = int(8.0 / (FRAME_MS / 1000.0))
        assert len(recorder.recording_buffer) == max_frames

    def test_boundary_indices_shift_with_trim(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=100)       # 3 s
        feed(recorder, n_voice=5)           # frames 100-104
        feed(recorder, n_silence=200)       # pushes past the 8 s bound
        # The voice frames must still be identified after the trim.
        assert recorder.speech_start_idx is not None
        idx = recorder.last_voice_idx
        assert recorder.recording_buffer[idx][0] == 5000


class TestSnapshot:
    def test_snapshot_last_second(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=50)  # 1.5 s
        snap = recorder.snapshot(1.0)
        assert snap.dtype == np.int16
        assert snap.size == 33 * 480  # int(1.0 s / 30 ms) frames

    def test_snapshot_short_buffer_is_whole_buffer(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=10)
        snap = recorder.snapshot(1.0)
        assert snap.size == 10 * 480

    def test_snapshot_empty_buffer(self):
        recorder = monitor_recorder()
        assert recorder.snapshot(1.0).size == 0


class TestHarvest:
    def test_harvest_with_speech(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=20)
        feed(recorder, n_voice=20)
        feed(recorder, n_silence=10)
        path = recorder.harvest_interrupt_clip()
        try:
            assert path is not None
            # Speech frames 20-39, pre-roll 16, post-roll 10:
            # clip = frames[4:50] = 46 frames = 1.38 s
            duration = clip_duration(path)
            assert 1.0 <= duration <= 1.6, duration
        finally:
            if path:
                import os
                os.unlink(path)
        assert recorder.monitor_mode is False
        assert recorder.recording_buffer == []
        assert recorder.speech_start_idx is None

    def test_harvest_without_speech(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=50)
        assert recorder.harvest_interrupt_clip() is None
        assert recorder.monitor_mode is False
        assert recorder.recording_buffer == []

    def test_monitor_sessions_do_not_leak(self):
        # First session sees speech; second must start clean.
        recorder = monitor_recorder()
        feed(recorder, n_voice=10)
        recorder.harvest_interrupt_clip()
        recorder.enter_monitor_mode()
        feed(recorder, n_silence=20)
        assert recorder.speech_start_idx is None
        assert recorder.harvest_interrupt_clip() is None


class TestPromote:
    """Session 4's fix: the detector fires ~1.0-1.5 s after speech
    onset — mid-utterance. Promote keeps the speech LIVE as the
    in-progress turn (committed by the EOU path when the user actually
    finishes) instead of harvesting a mid-sentence fragment."""

    def test_promote_with_ongoing_speech(self, trace_events):
        recorder = monitor_recorder()
        feed(recorder, n_silence=10)
        feed(recorder, n_voice=20)
        assert recorder.promote_monitor_to_recording() is True
        assert recorder.monitor_mode is False
        assert recorder.voice_detected is True
        # Speech ongoing: the clock is armed on the first silent frame.
        assert recorder.silence_start_time is None
        assert len(recorder.recording_buffer) == 30  # nothing wiped
        assert recorder.speech_start_idx is not None
        assert recorder.last_recording is None  # no WAV at trigger time
        kinds = [k for k, _ in trace_events if k == "interrupt.promote"]
        assert len(kinds) == 1

    def test_promote_with_ended_speech_arms_silence_clock(self):
        recorder = monitor_recorder()
        feed(recorder, n_voice=20)
        feed(recorder, n_silence=10)  # 0.3 s since the last voice frame
        before = time.time()
        assert recorder.promote_monitor_to_recording() is True
        silent_s = time.time() - recorder.silence_start_time
        # The clock starts at the last voice frame, not at promote time
        # (candidate pacing and the force ceiling see true silence).
        assert 0.25 <= silent_s <= 0.45, silent_s

    def test_promote_without_speech_resets(self):
        """Live test 2: webrtcvad missed the soft stop line the
        detector fired on — promote must SALVAGE the recent buffer
        (boundaries=fallback) instead of silently dropping the
        utterance; STT judges the audio downstream."""
        recorder = monitor_recorder()
        feed(recorder, n_silence=20)  # VAD flags nothing
        assert recorder.promote_monitor_to_recording() is True
        assert recorder.monitor_mode is False
        assert recorder.voice_detected is True
        # Fallback region: the last fallback_promote_seconds.
        fallback = int(2.5 / (FRAME_MS / 1000.0))
        expected_start = max(0, len(recorder.recording_buffer) - fallback)
        assert recorder.speech_start_idx == expected_start
        assert recorder.last_voice_idx == len(recorder.recording_buffer) - 1

    def test_promote_with_empty_buffer_returns_false(self):
        recorder = monitor_recorder()  # no frames captured at all
        assert recorder.promote_monitor_to_recording() is False
        assert recorder.voice_detected is False
        assert recorder.recording_buffer == []

    def test_promote_traces_boundaries_source(self, trace_events):
        recorder = monitor_recorder()
        feed(recorder, n_silence=10)
        feed(recorder, n_voice=20)
        assert recorder.promote_monitor_to_recording() is True
        promotes = [f for k, f in trace_events
                    if k == "interrupt.promote"]
        assert promotes[0]["boundaries"] == "vad"

        recorder2 = monitor_recorder()
        feed(recorder2, n_silence=20)
        assert recorder2.promote_monitor_to_recording() is True
        promotes = [f for k, f in trace_events
                    if k == "interrupt.promote"]
        assert promotes[-1]["boundaries"] == "fallback"

    def test_promote_when_not_recording_resets(self):
        recorder = monitor_recorder()
        feed(recorder, n_voice=10)
        recorder.is_recording = False
        assert recorder.promote_monitor_to_recording() is False
        assert recorder.recording_buffer == []
        assert recorder.voice_detected is False


class TestFlagOffRegression:
    def test_normal_mode_unchanged_by_monitor_code(self, tmp_path, monkeypatch):
        """No monitor mode: the EOU recorder path behaves exactly as
        PH3 built it (spot re-run of its core assertions)."""
        import time
        monkeypatch.setenv("BELLA_TURN_SILENCE", "1.5")
        recorder = BufferedRecorder()
        recorder.vad = FakeVad([False])
        recorder.is_recording = True
        recorder.voice_detected = True
        recorder.silence_start_time = time.time() - 1.5
        recorder._process_audio_chunk(SILENCE)
        assert recorder.should_stop is True
        assert recorder.monitor_mode is False

    def test_reset_clears_monitor_mode(self):
        recorder = monitor_recorder()
        recorder.reset_state()
        assert recorder.monitor_mode is False
