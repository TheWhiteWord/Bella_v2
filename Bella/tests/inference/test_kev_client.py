"""Tests for the Kev decision client (src/inference/kev_client.py).

Pins the wire the client speaks — request shape, response parse —
against the mock's /v1/systemone route, and every failure mode the
callers' fallback policies must handle.
"""
import httpx
import pytest
from mock_endpoint import (
    SYSTEMONE_ANSWERS,
    SYSTEMONE_ERROR,
    SYSTEMONE_RAW,
    SYSTEMONE_REQUESTS,
    SYSTEMONE_RESPONSE_P,
    MockEndpoint,
)

from src.inference import kev_client
from src.inference.kev_client import KevClientError, decide_text

STATE = "What was said to them: Hi.\n\nThe speaker replied:\n\"Hey.\""
QUESTIONS = {
    "length": "Does the reply stay under forty words?",
    "q2": "Does the reply open with an actual reaction?",
}


@pytest.fixture()
def mock_kev(monkeypatch):
    """A running mock endpoint wired in as the Kev decision plane."""
    SYSTEMONE_REQUESTS.clear()
    monkeypatch.setattr("mock_endpoint.SYSTEMONE_ANSWERS", None)
    monkeypatch.setattr("mock_endpoint.SYSTEMONE_RAW", None)
    monkeypatch.setattr("mock_endpoint.SYSTEMONE_ERROR", None)
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_KEV_BASE_URL", server.base_url)
    yield server
    server.stop()


def recorded_request() -> dict:
    """The newest /v1/systemone body seen by the mock."""
    return SYSTEMONE_REQUESTS[-1]


class TestDecideTextHappyPath:
    @pytest.mark.asyncio
    async def test_returns_p_true_per_question(self, mock_kev):
        result = await decide_text(STATE, QUESTIONS)
        assert set(result) == set(QUESTIONS)
        assert all(p == SYSTEMONE_RESPONSE_P for p in result.values())

    @pytest.mark.asyncio
    async def test_request_wire_is_pinned(self, mock_kev):
        await decide_text(STATE, QUESTIONS)
        body = recorded_request()
        assert body["model"] == kev_client.KEV_MODEL
        assert body["state"] == STATE
        for qid, question in QUESTIONS.items():
            assert body["questions"][qid] == {"type": "noul",
                                               "instructions": question}

    @pytest.mark.asyncio
    async def test_one_request_for_the_whole_batch(self, mock_kev):
        await decide_text(STATE, QUESTIONS)
        assert len(SYSTEMONE_REQUESTS) == 1


class TestDecideTextResponseRejects:
    @pytest.mark.asyncio
    async def test_missing_answer_rejects(self, monkeypatch, mock_kev):
        monkeypatch.setattr(
            "mock_endpoint.SYSTEMONE_ANSWERS",
            {"length": {"type": "noul", "noul": 0.9}})  # q2 unanswered
        with pytest.raises(KevClientError, match="q2"):
            await decide_text(STATE, QUESTIONS)

    @pytest.mark.asyncio
    async def test_wrong_answer_type_rejects(self, monkeypatch, mock_kev):
        monkeypatch.setattr(
            "mock_endpoint.SYSTEMONE_ANSWERS",
            {qid: {"type": "choice", "choice": "x",
                   "probabilities": {"x": 1.0}}
             for qid in QUESTIONS})
        with pytest.raises(KevClientError, match="noul"):
            await decide_text(STATE, QUESTIONS)

    @pytest.mark.asyncio
    async def test_probability_out_of_range_rejects(self, monkeypatch,
                                                    mock_kev):
        monkeypatch.setattr(
            "mock_endpoint.SYSTEMONE_ANSWERS",
            {qid: {"type": "noul", "noul": 1.5} for qid in QUESTIONS})
        with pytest.raises(KevClientError, match="range"):
            await decide_text(STATE, QUESTIONS)

    @pytest.mark.asyncio
    async def test_malformed_body_rejects(self, monkeypatch, mock_kev):
        monkeypatch.setattr("mock_endpoint.SYSTEMONE_RAW", [1, 2, 3])
        with pytest.raises(KevClientError):
            await decide_text(STATE, QUESTIONS)


class TestDecideTextInputValidation:
    @pytest.mark.asyncio
    async def test_empty_state_rejects(self, mock_kev):
        with pytest.raises(KevClientError, match="state"):
            await decide_text("   ", QUESTIONS)

    @pytest.mark.asyncio
    async def test_empty_questions_reject(self, mock_kev):
        with pytest.raises(KevClientError, match="questions"):
            await decide_text(STATE, {})

    @pytest.mark.asyncio
    async def test_blank_question_rejects(self, mock_kev):
        with pytest.raises(KevClientError, match="non-empty"):
            await decide_text(STATE, {"q1": "  "})


class TestDecideTextTransport:
    @pytest.mark.asyncio
    async def test_unreachable_endpoint_propagates(self, monkeypatch):
        monkeypatch.setenv("BELLA_KEV_BASE_URL", "http://127.0.0.1:1/v1")
        with pytest.raises(httpx.HTTPError):
            await decide_text(STATE, QUESTIONS, timeout=1.0)

    @pytest.mark.asyncio
    async def test_server_error_propagates(self, monkeypatch, mock_kev):
        monkeypatch.setattr("mock_endpoint.SYSTEMONE_ERROR",
                            "the decision model is not a decision model")
        with pytest.raises(httpx.HTTPStatusError):
            await decide_text(STATE, QUESTIONS)


class TestSystemoneUrl:
    def test_default_derives_from_plane_root(self, monkeypatch):
        from src.inference import config
        monkeypatch.delenv("BELLA_KEV_BASE_URL", raising=False)
        monkeypatch.setenv("BELLA_BASE_URL", "http://localhost:8080/v1")
        assert (config.kev_systemone_url()
                == "http://localhost:8080/upstream/kev_4b/v1/systemone")

    def test_base_url_override(self, monkeypatch):
        from src.inference import config
        monkeypatch.setenv("BELLA_KEV_BASE_URL", "http://127.0.0.1:9931/v1")
        assert (config.kev_systemone_url()
                == "http://127.0.0.1:9931/v1/systemone")
