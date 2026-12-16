"""Tests for the Jev-backed turn-end decider (policy level).

The transport (wire format, error shapes) is pinned by the
jev_client tests against the mock endpoint; here the client is
monkeypatched so these tests are purely about policy: threshold,
force ceiling, trace events, and error propagation.
"""
import httpx
import numpy as np
import pytest

from src.inference import jev_client
from src.inference.jev_client import JevClientError, JevDecision
from src.utility import tracer as tracer_module
from src.utility.turn_end_decider import (
    COMMIT_THRESHOLD,
    EOU_QUESTION,
    FORCE_COMMIT_SILENCE_S,
    JevTurnEndDecider,
)

TAIL = np.zeros(16000, dtype=np.int16)


def make_decider(monkeypatch, p_true=0.95, wall_ms=28.0):
    """A decider whose client always answers the given decision."""
    calls = []

    async def fake_decide(audio, question, decision_type="noul", timeout=0.5):
        calls.append({"audio": audio, "question": question})
        return JevDecision(p_true=p_true, wall_ms=wall_ms)

    monkeypatch.setattr(jev_client, "decide", fake_decide)
    return JevTurnEndDecider(), calls


@pytest.fixture
def trace_events(monkeypatch, tmp_path):
    """Capture tracer events instead of writing the JSONL file."""
    events = []
    monkeypatch.setattr(tracer_module.tracer, "event",
                        lambda kind, **fields: events.append((kind, fields)))
    return events


class TestCommitPolicy:
    @pytest.mark.asyncio
    async def test_commits_at_threshold(self, monkeypatch, trace_events):
        decider, calls = make_decider(monkeypatch, p_true=COMMIT_THRESHOLD)
        result = await decider.should_commit(TAIL, silence_s=0.4)
        assert result.commit is True
        assert result.source == "eou"
        assert result.p_true == COMMIT_THRESHOLD
        assert result.wall_ms == 28.0

    @pytest.mark.asyncio
    async def test_holds_below_threshold(self, monkeypatch, trace_events):
        decider, _ = make_decider(monkeypatch, p_true=COMMIT_THRESHOLD - 0.001)
        result = await decider.should_commit(TAIL, silence_s=0.4)
        assert result.commit is False
        assert result.source == "eou"
        assert result.p_true is not None

    @pytest.mark.asyncio
    async def test_asks_the_eou_question(self, monkeypatch, trace_events):
        decider, calls = make_decider(monkeypatch)
        await decider.should_commit(TAIL, silence_s=0.4)
        assert len(calls) == 1
        assert calls[0]["question"] == EOU_QUESTION
        assert calls[0]["audio"] is TAIL


class TestForceCeiling:
    @pytest.mark.asyncio
    async def test_force_commits_without_a_query(self, monkeypatch, trace_events):
        decider, calls = make_decider(monkeypatch)
        result = await decider.should_commit(
            TAIL, silence_s=FORCE_COMMIT_SILENCE_S
        )
        assert result.commit is True
        assert result.source == "eou-force"
        assert calls == []  # the ceiling is the point: no model in the path

    @pytest.mark.asyncio
    async def test_just_below_ceiling_still_queries(self, monkeypatch, trace_events):
        decider, calls = make_decider(monkeypatch, p_true=0.1)
        result = await decider.should_commit(
            TAIL, silence_s=FORCE_COMMIT_SILENCE_S - 0.01
        )
        assert result.commit is False
        assert len(calls) == 1


class TestTrace:
    @pytest.mark.asyncio
    async def test_query_is_traced_with_threshold(
        self, monkeypatch, trace_events
    ):
        decider, _ = make_decider(monkeypatch, p_true=0.7, wall_ms=33.3)
        await decider.should_commit(TAIL, silence_s=0.4)
        assert trace_events == [
            ("eou.query", {"p_true": 0.7, "wall_ms": 33.3,
                           "threshold": COMMIT_THRESHOLD})
        ]

    @pytest.mark.asyncio
    async def test_force_commit_is_traced_without_query_fields(
        self, monkeypatch, trace_events
    ):
        decider, _ = make_decider(monkeypatch)
        await decider.should_commit(TAIL, silence_s=6.0)
        kind, fields = trace_events[0]
        assert kind == "eou.force"
        assert fields["source"] == "eou-force"
        assert fields["silence_s"] == 6.0
        assert "p_true" not in fields and "wall_ms" not in fields


class TestErrorPropagation:
    @pytest.mark.asyncio
    async def test_client_error_propagates(self, monkeypatch, trace_events):
        async def failing_decide(audio, question, **kwargs):
            raise JevClientError("bad schema")

        monkeypatch.setattr(jev_client, "decide", failing_decide)
        decider = JevTurnEndDecider()
        with pytest.raises(JevClientError):
            await decider.should_commit(TAIL, silence_s=0.4)

    @pytest.mark.asyncio
    async def test_transport_error_propagates(self, monkeypatch, trace_events):
        async def failing_decide(audio, question, **kwargs):
            raise httpx.ConnectError("unreachable")

        monkeypatch.setattr(jev_client, "decide", failing_decide)
        decider = JevTurnEndDecider()
        with pytest.raises(httpx.ConnectError):
            await decider.should_commit(TAIL, silence_s=0.4)
