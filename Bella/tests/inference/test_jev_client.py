"""Tests for the Jev decision client (src/inference/jev_client.py).

Pins the wire the client speaks — request shape, encoding, response
parse — against the mock's tasks/run route, and every failure mode
the callers' fallback policies must handle.
"""
import base64

import httpx
import numpy as np
import pytest
from mock_endpoint import (
    JEV_TASK_DELAY_S,
    JEV_TASK_OPTIONS,
    JEV_TASK_REQUESTS,
    JEV_TASK_RESPONSE_P,
    JEV_TASK_WALL_MS,
    MockEndpoint,
)

from src.inference import config, jev_client
from src.inference.jev_client import JevClientError, decide

SILENCE = np.zeros(1600, dtype=np.int16)  # 0.1 s of mono 16 kHz
QUESTION = "Is anyone speaking in this audio?"


@pytest.fixture()
def mock_jev(monkeypatch):
    """A running mock endpoint wired in as the Jev decision plane."""
    JEV_TASK_REQUESTS.clear()
    monkeypatch.setattr("mock_endpoint.JEV_TASK_DELAY_S", 0.0)
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_JEV_BASE_URL", server.base_url)
    yield server
    server.stop()


def recorded_request() -> dict:
    """The newest tasks/run body seen by the mock."""
    return JEV_TASK_REQUESTS[-1]


class TestDecideHappyPath:
    @pytest.mark.asyncio
    async def test_parses_probability_and_wall_ms(self, mock_jev):
        decision = await decide(SILENCE, QUESTION)
        assert decision.p_true == JEV_TASK_RESPONSE_P
        assert decision.wall_ms == JEV_TASK_WALL_MS

    @pytest.mark.asyncio
    async def test_request_wire_is_pinned(self, mock_jev):
        await decide(SILENCE, QUESTION)
        body = recorded_request()
        assert body["model"] == "qwen_audio_jev"
        request = body["request"]
        assert request["text"] == QUESTION
        assert request["options"]["decision_type"] == "noul"
        assert request["options"]["question_id"] == "q1"
        # Raw base64 WAV: decodes, RIFF header, no data: URI prefix.
        encoded = request["audio_base64"]
        assert not encoded.startswith("data:")
        decoded = base64.b64decode(encoded)
        assert decoded[:4] == b"RIFF"

    @pytest.mark.asyncio
    async def test_raw_pcm_bytes_accepted(self, mock_jev):
        decision = await decide(SILENCE.tobytes(), QUESTION)
        assert decision.p_true == JEV_TASK_RESPONSE_P
        decoded = base64.b64decode(recorded_request()["request"]["audio_base64"])
        assert decoded[:4] == b"RIFF"

    @pytest.mark.asyncio
    async def test_fresh_http_client_per_request(self, mock_jev, monkeypatch):
        built = []

        class CountingClient(httpx.AsyncClient):
            def __init__(self, *args, **kwargs):
                built.append(kwargs)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", CountingClient)
        await decide(SILENCE, QUESTION)
        await decide(SILENCE, QUESTION)
        assert len(built) == 2


class TestDecideValidation:
    @pytest.mark.asyncio
    async def test_float_audio_rejected(self, mock_jev):
        with pytest.raises(JevClientError):
            await decide(np.zeros(1600, dtype=np.float32), QUESTION)

    @pytest.mark.asyncio
    async def test_stereo_audio_rejected(self, mock_jev):
        with pytest.raises(JevClientError):
            await decide(np.zeros((1600, 2), dtype=np.int16), QUESTION)

    @pytest.mark.asyncio
    async def test_odd_length_bytes_rejected(self, mock_jev):
        with pytest.raises(JevClientError):
            await decide(b"\x01", QUESTION)

    @pytest.mark.asyncio
    async def test_empty_audio_rejected(self, mock_jev):
        with pytest.raises(JevClientError):
            await decide(np.array([], dtype=np.int16), QUESTION)

    @pytest.mark.asyncio
    async def test_empty_question_rejected(self, mock_jev):
        with pytest.raises(JevClientError):
            await decide(SILENCE, "   ")


class TestDecideFailures:
    @pytest.mark.asyncio
    async def test_unreachable_endpoint_raises(self, monkeypatch):
        monkeypatch.setenv("BELLA_JEV_BASE_URL", "http://127.0.0.1:9/v1")
        with pytest.raises(httpx.ConnectError):
            await decide(SILENCE, QUESTION)

    @pytest.mark.asyncio
    async def test_non_200_raises(self, mock_jev, monkeypatch):
        # Make the client's own options unknown to the mock so the
        # real HTTP layer returns a 400 the caller must handle.
        monkeypatch.setattr("mock_endpoint.JEV_TASK_OPTIONS", ())
        with pytest.raises(httpx.HTTPStatusError):
            await decide(SILENCE, QUESTION)

    @pytest.mark.asyncio
    async def test_timeout_raises(self, mock_jev, monkeypatch):
        monkeypatch.setattr("mock_endpoint.JEV_TASK_DELAY_S", 0.2)
        with pytest.raises(httpx.TimeoutException):
            await decide(SILENCE, QUESTION, timeout=0.05)

    @pytest.mark.asyncio
    async def test_malformed_response_raises(self, mock_jev, monkeypatch):
        async def fake_post(url, payload, timeout):
            return {}

        monkeypatch.setattr(jev_client, "_post", fake_post)
        with pytest.raises(JevClientError):
            await decide(SILENCE, QUESTION)

    @pytest.mark.asyncio
    async def test_wrong_schema_raises(self, mock_jev, monkeypatch):
        async def fake_post(url, payload, timeout):
            return {"custom_schema_output": {"schema": "other.v1"}}

        monkeypatch.setattr(jev_client, "_post", fake_post)
        with pytest.raises(JevClientError, match="schema"):
            await decide(SILENCE, QUESTION)

    @pytest.mark.asyncio
    async def test_probability_out_of_range_raises(self, mock_jev, monkeypatch):
        async def fake_post(url, payload, timeout):
            return {
                "custom_schema_output": {
                    "schema": "qwen_audio_jev.decision.v1",
                    "data": {"answers": {"q1": {"type": "noul", "noul": 1.5}}},
                },
                "timing": {"wall_ms": 1.0},
            }

        monkeypatch.setattr(jev_client, "_post", fake_post)
        with pytest.raises(JevClientError, match="range"):
            await decide(SILENCE, QUESTION)


class TestTasksUrl:
    def test_override_base_url_is_used(self, monkeypatch):
        monkeypatch.setenv("BELLA_JEV_BASE_URL", "http://127.0.0.1:9000/v1/")
        assert config.jev_tasks_url() == (
            "http://127.0.0.1:9000/v1/tasks/run"
        )

    def test_default_derives_from_plane_root(self, monkeypatch):
        monkeypatch.delenv("BELLA_JEV_BASE_URL", raising=False)
        monkeypatch.setenv("BELLA_BASE_URL", "http://localhost:8080/v1")
        assert config.jev_tasks_url() == (
            "http://localhost:8080/upstream/qwen_audio_jev/v1/tasks/run"
        )

    def test_default_without_v1_suffix(self, monkeypatch):
        monkeypatch.delenv("BELLA_JEV_BASE_URL", raising=False)
        monkeypatch.setenv("BELLA_BASE_URL", "http://localhost:8080")
        assert config.jev_tasks_url() == (
            "http://localhost:8080/upstream/qwen_audio_jev/v1/tasks/run"
        )
