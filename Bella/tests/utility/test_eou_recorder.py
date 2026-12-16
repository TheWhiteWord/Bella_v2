"""Tests for the recorder's turn-end candidate policy (stage 2, BELLA_EOU).

Drives `_process_audio_chunk` and `_decide_turn_end` directly with
synthetic frames and fake deciders — no live audio, no endpoint. The
decider module itself is covered by test_turn_end_decider.py; these
tests pin the RECORDER's side: candidate pacing, commit paths,
fallback to the fixed timer, and the turn.commit trace.
"""
import time

import numpy as np
import pytest

from src.utility import tracer as tracer_module
from src.utility.buffered_recorder import BufferedRecorder
from src.utility.turn_end_decider import CommitDecision

from .test_buffered_recorder import FakeVad

SILENCE_FRAME = np.zeros(480, dtype=np.int16).tobytes()


class FakeDecider:
    """Scriptable stand-in for JevTurnEndDecider."""

    def __init__(self, decision=None, error=None):
        self.decision = decision or CommitDecision(
            commit=False, source="eou", p_true=0.1, wall_ms=5.0
        )
        self.error = error
        self.calls = []

    async def should_commit(self, tail, silence_s):
        self.calls.append({"tail": tail, "silence_s": silence_s})
        if self.error:
            raise self.error
        return self.decision


@pytest.fixture
def trace_events(monkeypatch):
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


def armed_recorder(decider=None, silence_s=0.0):
    """A recorder mid-turn: voice was detected, silence is running."""
    recorder = BufferedRecorder()
    recorder.vad = FakeVad([False])
    recorder.is_recording = True
    recorder.voice_detected = True
    recorder.turn_end_decider = decider
    recorder.silence_start_time = time.time() - silence_s
    return recorder


def commit_events(trace_events):
    return [f for kind, f in trace_events if kind == "turn.commit"]


class TestCandidatePolicy:
    def test_candidate_raised_at_delay(self, trace_events):
        recorder = armed_recorder(FakeDecider(), silence_s=0.41)
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is True

    def test_candidate_not_raised_below_delay(self, trace_events):
        recorder = armed_recorder(FakeDecider(), silence_s=0.39)
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is False
        assert recorder.should_stop is False  # timer suspended, not fired

    def test_candidate_re_raises_at_next_poll_boundary(self, trace_events):
        recorder = armed_recorder(FakeDecider(), silence_s=0.79)
        recorder._eou_polls_done = 1  # one hold already consumed
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is False

        recorder.silence_start_time = time.time() - 0.81
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is True

    def test_voice_resumes_speaking_clears_candidate(self, trace_events):
        recorder = armed_recorder(FakeDecider(), silence_s=0.5)
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is True

        recorder.vad = FakeVad([True])
        for _ in range(10):  # debounce: 10 frames = 300 ms of speech
            recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is False
        assert recorder._eou_polls_done == 0
        assert recorder.silence_start_time is None


class TestCommitPaths:
    def test_timer_commits_without_decider(self, trace_events):
        # Flag OFF path: no decider, byte-for-byte today's behavior
        # (plus the additive turn.commit trace).
        recorder = armed_recorder(None, silence_s=1.5)
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder.should_stop is True
        commits = commit_events(trace_events)
        assert len(commits) == 1
        assert commits[0]["source"] == "timer"
        assert commits[0]["silence_ms"] >= 1500

    @pytest.mark.asyncio
    async def test_decider_commit_stops_turn(self, trace_events):
        decider = FakeDecider(CommitDecision(commit=True, source="eou",
                                             p_true=0.95, wall_ms=28.0))
        recorder = armed_recorder(decider, silence_s=0.45)
        await recorder._decide_turn_end()
        assert recorder.should_stop is True
        commits = commit_events(trace_events)
        assert len(commits) == 1
        assert commits[0]["source"] == "eou"

    @pytest.mark.asyncio
    async def test_decider_hold_keeps_listening(self, trace_events):
        decider = FakeDecider(CommitDecision(commit=False, source="eou",
                                             p_true=0.1, wall_ms=5.0))
        recorder = armed_recorder(decider, silence_s=0.4)
        await recorder._decide_turn_end()
        assert recorder.should_stop is False
        assert recorder._eou_polls_done == 1
        assert commit_events(trace_events) == []

        # Next poll boundary re-raises the candidate for another ask.
        recorder.silence_start_time = time.time() - 0.81
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder._eou_candidate is True

    @pytest.mark.asyncio
    async def test_decider_receives_tail_and_silence(self, trace_events):
        decider = FakeDecider(CommitDecision(commit=True, source="eou-force"))
        recorder = armed_recorder(decider, silence_s=5.1)
        recorder.recording_buffer = [np.zeros(480, dtype=np.int16)
                                     for _ in range(300)]  # 9 s buffered
        await recorder._decide_turn_end()
        assert len(decider.calls) == 1
        call = decider.calls[0]
        # 8 s tail = int(8.0 * 16000 / 480) = 266 frames of 480 samples
        assert call["tail"].shape == (266 * 480,)
        assert call["silence_s"] == pytest.approx(5.1, abs=0.1)
        # The recorder honors whatever source the decider returned.
        assert commit_events(trace_events)[0]["source"] == "eou-force"

    @pytest.mark.asyncio
    async def test_short_buffer_tail_is_whole_buffer(self, trace_events):
        decider = FakeDecider()
        recorder = armed_recorder(decider, silence_s=0.4)
        recorder.recording_buffer = [np.zeros(480, dtype=np.int16)
                                     for _ in range(50)]
        await recorder._decide_turn_end()
        assert decider.calls[0]["tail"].shape == (50 * 480,)


class TestFallback:
    @pytest.mark.asyncio
    async def test_decider_failure_switches_to_timer(self, trace_events):
        decider = FakeDecider(error=RuntimeError("endpoint unreachable"))
        recorder = armed_recorder(decider, silence_s=0.45)
        await recorder._decide_turn_end()
        # No commit from the failure itself; fallback traced.
        assert recorder.should_stop is False
        assert recorder._eou_fallback is True
        assert recorder._eou_candidate is False
        kinds = [kind for kind, _ in trace_events]
        assert "eou.fallback" in kinds

        # The fixed timer owns the rest of the turn: when the silence
        # clock reaches BELLA_TURN_SILENCE the next chunk commits.
        recorder.silence_start_time = time.time() - 1.5
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert recorder.should_stop is True
        commits = commit_events(trace_events)
        assert len(commits) == 1
        assert commits[0]["source"] == "timer"

    @pytest.mark.asyncio
    async def test_fallback_does_not_call_decider_again(self, trace_events):
        decider = FakeDecider(error=RuntimeError("timeout"))
        recorder = armed_recorder(decider, silence_s=0.45)
        await recorder._decide_turn_end()
        recorder.silence_start_time = time.time() - 1.5
        recorder._process_audio_chunk(SILENCE_FRAME)  # timer commits
        assert recorder.should_stop is True
        assert len(decider.calls) == 1  # one failure, no retry storm


class TestTraceDiscipline:
    def test_external_stop_is_not_a_turn_commit(self, trace_events):
        recorder = armed_recorder(FakeDecider(), silence_s=0.2)
        recorder.should_stop = True  # loop turn transition, not a commit
        recorder._process_audio_chunk(SILENCE_FRAME)
        assert commit_events(trace_events) == []
