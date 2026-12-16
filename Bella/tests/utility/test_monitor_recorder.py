"""Tests for the recorder's monitor mode (stage 1, BELLA_BARGE_IN).

Synthetic frames + FakeVad, same patterns as test_buffered_recorder.py
and test_eou_recorder.py. No live audio, no endpoint: the detector that
consumes these windows is PH4TSK2's; these pin the RECORDER's side —
suppression, bounded buffer, snapshot, and the interrupt-clip harvest.
"""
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
        feed(recorder, n_silence=200)  # 6 s
        max_frames = int(5.0 / (FRAME_MS / 1000.0))
        assert len(recorder.recording_buffer) == max_frames

    def test_boundary_indices_shift_with_trim(self):
        recorder = monitor_recorder()
        feed(recorder, n_silence=100)       # 3 s
        feed(recorder, n_voice=5)           # frames 100-104
        feed(recorder, n_silence=100)       # pushes past the 5 s bound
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
