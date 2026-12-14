"""Unit tests for the recorder's speech-boundary clip trimming."""
import json
import wave

import numpy as np
import pytest

from src.utility import tracer as tracer_module
from src.utility.buffered_recorder import BufferedRecorder

SILENCE_FRAMES = 100  # 3.0 s of leading silence
VOICE_FRAMES = 50     # 1.5 s of speech
TRAILING_FRAMES = 100 # 3.0 s of end-of-turn silence (30 ms frames)


class FakeVad:
    """Returns scripted voice flags per 30 ms frame."""
    def __init__(self, flags):
        self.flags = flags
        self.i = 0

    def is_speech(self, chunk, rate):
        value = self.flags[min(self.i, len(self.flags) - 1)]
        self.i += 1
        return value


def feed_and_save(recorder):
    frame = np.full(480, 300, dtype=np.int16).tobytes()
    recorder.is_recording = True
    for _ in range(SILENCE_FRAMES + VOICE_FRAMES + TRAILING_FRAMES):
        recorder._process_audio_chunk(frame)
    return recorder._save_audio_file()


def test_clip_is_trimmed_to_speech(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TRACE", "1")
    monkeypatch.setenv("BELLA_TRACE_FILE", str(tmp_path / "trace.jsonl"))
    tracer_module.tracer.path = str(tmp_path / "trace.jsonl")
    tracer_module.tracer.enabled = True

    recorder = BufferedRecorder()
    recorder.vad = FakeVad([False] * SILENCE_FRAMES + [True] * VOICE_FRAMES
                          + [False] * TRAILING_FRAMES)

    filename = feed_and_save(recorder)
    assert filename

    with wave.open(filename, "rb") as wf:
        duration = wf.getnframes() / wf.getframerate()

    # Speech window: 1.5 s + 0.5 s pre-roll + 0.3 s post-roll = 2.3 s
    assert 2.0 <= duration <= 2.6, duration

    # The trace reports what was sent vs what was captured
    events = [json.loads(l) for l in open(tracer_module.tracer.path)]
    clip_events = [e for e in events if e["kind"] == "recorder.clip"]
    assert len(clip_events) == 1
    assert 2.0 <= clip_events[0]["seconds"] <= 2.6
    assert clip_events[0]["captured"] == pytest.approx(7.5, abs=0.1)


def test_reset_clears_speech_boundaries():
    recorder = BufferedRecorder()
    recorder.speech_start_idx = 10
    recorder.last_voice_idx = 20
    recorder.reset_state()
    assert recorder.speech_start_idx is None
    assert recorder.last_voice_idx is None


def test_silence_timeout_from_env(monkeypatch):
    monkeypatch.setenv("BELLA_TURN_SILENCE", "0.8")
    assert BufferedRecorder().silence_timeout == 0.8
    monkeypatch.delenv("BELLA_TURN_SILENCE")
    assert BufferedRecorder().silence_timeout == 1.5
