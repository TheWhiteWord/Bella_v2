"""Tests for the Jev interrupt detector (stage 1 policy level).

The transport is pinned by the jev_client tests; here the client is
monkeypatched so the tests are purely about the trigger grammar: the
PH2 operating point (p >= 0.6, 2 consecutive — live-tuned), trace
events, pacing, and the one-shot degradation. The confident-follower
OR-path was removed in PH5 session 8 (first and only live effect: a
false stop on an amused reaction; no live stop ever depended on it) —
these tests pin streak-only semantics. Timing is compressed by
patching HOP_SECONDS.
"""
import asyncio

import numpy as np
import pytest

from src.inference import jev_client
from src.inference.jev_client import JevDecision
from src.utility import interrupt_detector as module
from src.utility import tracer as tracer_module
from src.utility.interrupt_detector import (
    CONSECUTIVE_WINDOWS,
    INTERRUPT_QUESTION,
    TRIGGER_THRESHOLD,
    WINDOW_SECONDS,
    InterruptDetector,
)

WINDOW = np.zeros(16000, dtype=np.int16)


class FakeDecide:
    """Scripted p_true sequence; records every call."""

    def __init__(self, p_values, error=None, delay=0.0):
        self.p_values = list(p_values)
        self.error = error
        self.delay = delay
        self.calls = []

    async def __call__(self, audio, question, decision_type="noul",
                       timeout=0.5):
        self.calls.append({"audio": audio, "question": question})
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        index = min(len(self.calls) - 1, len(self.p_values) - 1)
        return JevDecision(p_true=self.p_values[index], wall_ms=15.0)


class Recorder:
    """Mutable test double for the loop-side callbacks."""

    def __init__(self):
        self.interrupts = 0
        self.degraded = 0
        self.active = True

    async def on_interrupt(self):
        self.interrupts += 1

    async def on_degraded(self):
        self.degraded += 1


@pytest.fixture
def fast_hop(monkeypatch):
    monkeypatch.setattr(module, "HOP_SECONDS", 0.01)


@pytest.fixture
def trace_events(monkeypatch):
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


def kinds(trace_events):
    return [k for k, _ in trace_events]


async def run_detector(monkeypatch, fake, recorder, max_s=2.0):
    monkeypatch.setattr(jev_client, "decide", fake)
    task = asyncio.create_task(InterruptDetector().run(
        window_source=lambda: WINDOW,
        on_interrupt=recorder.on_interrupt,
        is_active=lambda: recorder.active,
        on_degraded=recorder.on_degraded,
        epoch=7,
    ))
    await asyncio.wait_for(task, timeout=max_s)
    return task


class TestStreakGrammar:
    @pytest.mark.asyncio
    async def test_two_consecutive_above_trigger(self, monkeypatch, fast_hop,
                                                 trace_events):
        fake = FakeDecide([0.9, 0.9])
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        assert recorder.interrupts == 1
        assert len(fake.calls) == CONSECUTIVE_WINDOWS

    @pytest.mark.asyncio
    async def test_threshold_boundary_is_inclusive(self, monkeypatch, fast_hop,
                                                   trace_events):
        fake = FakeDecide([TRIGGER_THRESHOLD] * CONSECUTIVE_WINDOWS)
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        assert recorder.interrupts == 1

    @pytest.mark.asyncio
    async def test_below_threshold_resets_streak(self, monkeypatch, fast_hop,
                                                 trace_events):
        # Alternating above/below (both under the confidence bar):
        # never 2 in a row, no confident-follower pair.
        fake = FakeDecide([0.7, 0.59, 0.7, 0.59, 0.7, 0.59, 0.59])
        recorder = Recorder()
        monkeypatch.setattr(jev_client, "decide", fake)
        task = asyncio.create_task(InterruptDetector().run(
            window_source=lambda: WINDOW,
            on_interrupt=recorder.on_interrupt,
            is_active=lambda: len(fake.calls) < 7,
            epoch=7,
        ))
        await asyncio.wait_for(task, timeout=1.0)
        assert recorder.interrupts == 0
        assert len(fake.calls) == 7

    @pytest.mark.asyncio
    async def test_is_active_false_stops_mid_streak(self, monkeypatch, fast_hop,
                                                    trace_events):
        fake = FakeDecide([0.9])
        recorder = Recorder()
        monkeypatch.setattr(jev_client, "decide", fake)
        task = asyncio.create_task(InterruptDetector().run(
            window_source=lambda: WINDOW,
            on_interrupt=recorder.on_interrupt,
            # Stop after one poll: streak 1, never reaching the trigger.
            is_active=lambda: len(fake.calls) < 1,
            epoch=7,
        ))
        await asyncio.wait_for(task, timeout=1.0)
        assert recorder.interrupts == 0
        assert len(fake.calls) == 1


class TestTrace:
    @pytest.mark.asyncio
    async def test_detect_traced_per_poll_with_streak(self, monkeypatch, fast_hop,
                                                      trace_events):
        fake = FakeDecide([0.9, 0.2, 0.2, 0.9, 0.9])
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        detects = [f for k, f in trace_events if k == "interrupt.detect"]
        assert len(detects) == 5
        assert detects[0]["p_true"] == 0.9
        assert detects[0]["window_s"] == WINDOW_SECONDS
        # streak AFTER each poll: 1, reset, reset, 1, 2 (commit on 2)
        assert [d["streak"] for d in detects] == [1, 0, 0, 1, 2]

    @pytest.mark.asyncio
    async def test_commit_traced_once_with_epoch(self, monkeypatch, fast_hop,
                                                 trace_events):
        fake = FakeDecide([0.9, 0.9])
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        commits = [f for k, f in trace_events if k == "interrupt.commit"]
        assert len(commits) == 1
        assert commits[0]["epoch"] == 7
        assert commits[0]["detector_model"] == "jev"


class TestQuestionAndWindow:
    @pytest.mark.asyncio
    async def test_exact_question_and_window_passed(self, monkeypatch,
                                                    fast_hop, trace_events):
        fake = FakeDecide([0.1, 0.1])
        recorder = Recorder()
        monkeypatch.setattr(jev_client, "decide", fake)
        task = asyncio.create_task(InterruptDetector().run(
            window_source=lambda: WINDOW,
            on_interrupt=recorder.on_interrupt,
            # Stop after two polls so the task ends on its own.
            is_active=lambda: len(fake.calls) < 2,
            epoch=7,
        ))
        await asyncio.wait_for(task, timeout=1.0)
        assert len(fake.calls) == 2
        for call in fake.calls:
            assert call["question"] == INTERRUPT_QUESTION
            assert call["audio"] is WINDOW


class TestDegradation:
    @pytest.mark.asyncio
    async def test_first_failure_degrades_and_stops(self, monkeypatch, fast_hop,
                                                    trace_events):
        fake = FakeDecide([], error=RuntimeError("endpoint unreachable"))
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        assert recorder.degraded == 1
        assert recorder.interrupts == 0
        assert len(fake.calls) == 1  # one failure, no retry storm
        assert "interrupt.degrade" in kinds(trace_events)

    @pytest.mark.asyncio
    async def test_degrade_fields(self, monkeypatch, fast_hop, trace_events):
        fake = FakeDecide([], error=RuntimeError("timeout"))
        recorder = Recorder()
        await run_detector(monkeypatch, fake, recorder)
        degrade = [f for k, f in trace_events
                   if k == "interrupt.degrade"][0]
        assert degrade["detector_model"] == "jev"
        assert "error" in degrade


class TestSlowDecisions:
    @pytest.mark.asyncio
    async def test_slow_decision_is_skip_not_backlog(self, monkeypatch,
                                                            trace_events):
        # Decision delay > hop: polls stay sequential, no queue grows.
        fake = FakeDecide([0.9, 0.9], delay=0.05)
        recorder = Recorder()
        monkeypatch.setattr(jev_client, "decide", fake)
        task = asyncio.create_task(InterruptDetector().run(
            window_source=lambda: WINDOW,
            on_interrupt=recorder.on_interrupt,
            is_active=lambda: recorder.active,
            epoch=1,
        ))
        await asyncio.wait_for(task, timeout=3.0)
        assert recorder.interrupts == 1
        # Exactly 2 sequential decisions — nothing queued behind.
        assert len(fake.calls) == 2
