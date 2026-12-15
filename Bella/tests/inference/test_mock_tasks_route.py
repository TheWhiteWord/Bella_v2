"""Tests for the mock's /v1/tasks/run route (qwen_audio_jev decisions).

These pin the mock's wire behavior — the shape PH1TSK2's jev_client
parses and the traps it must not trip — against the survey's recorded
audiocpp_server behavior (tasks/turn-taking/research/
jev-http-route-survey.md, sections 1.1-1.5).
"""
import httpx
import pytest
from mock_endpoint import (
    JEV_TASK_REQUESTS,
    JEV_TASK_RESPONSE_P,
    JEV_TASK_WALL_MS,
    MockEndpoint,
)


@pytest.fixture()
def mock_tasks():
    """A running mock endpoint for /v1/tasks/run requests."""
    JEV_TASK_REQUESTS.clear()
    server = MockEndpoint().start()
    yield server
    server.stop()


def valid_body(text: str = "Is anyone speaking in this audio?", **overrides) -> dict:
    """A well-formed noul decision request body."""
    body = {
        "model": "qwen_audio_jev",
        "request": {
            "audio_base64": "UklGRi4uLg==",
            "text": text,
            "options": {"decision_type": "noul"},
        },
    }
    for key, value in overrides.items():
        body[key] = value
    return body


def run_task(server, body) -> httpx.Response:
    """POST a task body to the running mock."""
    with httpx.Client() as client:
        return client.post(server.base_url + "/tasks/run", json=body)


class TestTasksRunHappyPath:
    def test_decision_shape_matches_wire_format(self, mock_tasks):
        response = run_task(mock_tasks, valid_body())
        assert response.status_code == 200
        payload = response.json()
        assert payload["custom_schema_output"]["schema"] == (
            "qwen_audio_jev.decision.v1"
        )
        answer = payload["custom_schema_output"]["data"]["answers"]["q1"]
        assert answer["type"] == "noul"
        assert answer["noul"] == JEV_TASK_RESPONSE_P
        assert payload["timing"]["wall_ms"] == JEV_TASK_WALL_MS

    def test_probability_is_controllable(self, mock_tasks, monkeypatch):
        import mock_endpoint
        monkeypatch.setattr(mock_endpoint, "JEV_TASK_RESPONSE_P", 0.42)
        response = run_task(mock_tasks, valid_body())
        answer = response.json()["custom_schema_output"]["data"]["answers"]["q1"]
        assert answer["noul"] == 0.42

    def test_question_id_option_names_the_answer(self, mock_tasks):
        body = valid_body()
        body["request"]["options"]["question_id"] = "q7"
        response = run_task(mock_tasks, body)
        answers = response.json()["custom_schema_output"]["data"]["answers"]
        assert "q7" in answers

    def test_options_values_as_strings_pass(self, mock_tasks):
        # The real server converts option values to strings; string
        # decision_type is the normal wire form and must be accepted.
        body = valid_body()
        body["request"]["options"]["decision_type"] = "noul"
        response = run_task(mock_tasks, body)
        assert response.status_code == 200

    def test_request_bodies_are_recorded(self, mock_tasks):
        run_task(mock_tasks, valid_body())
        run_task(mock_tasks, valid_body(text="Another question?"))
        assert len(JEV_TASK_REQUESTS) == 2
        assert JEV_TASK_REQUESTS[0]["model"] == "qwen_audio_jev"
        assert JEV_TASK_REQUESTS[1]["request"]["text"] == "Another question?"


class TestTasksRunRejects:
    def test_missing_model_key_is_rejected(self, mock_tasks):
        body = valid_body()
        del body["model"]
        response = run_task(mock_tasks, body)
        assert response.status_code == 400

    def test_missing_request_object_is_rejected(self, mock_tasks):
        response = run_task(mock_tasks, {"model": "qwen_audio_jev"})
        assert response.status_code == 400

    def test_missing_question_is_rejected(self, mock_tasks):
        body = valid_body()
        del body["request"]["text"]
        response = run_task(mock_tasks, body)
        assert response.status_code == 400

    def test_empty_question_is_rejected(self, mock_tasks):
        response = run_task(mock_tasks, valid_body(text="   "))
        assert response.status_code == 400

    def test_conflicting_text_and_question_is_rejected(self, mock_tasks):
        body = valid_body()
        body["request"]["options"]["question"] = "A different question?"
        response = run_task(mock_tasks, body)
        assert response.status_code == 400

    def test_unknown_option_is_rejected_and_named(self, mock_tasks):
        body = valid_body()
        body["request"]["options"]["nuke_the_gpu"] = "true"
        response = run_task(mock_tasks, body)
        assert response.status_code == 400
        message = response.json()["error"]["message"]
        assert "nuke_the_gpu" in message
        assert "model_specs/qwen_audio_jev.json" in message

    def test_audio_and_audio_base64_are_mutually_exclusive(self, mock_tasks):
        body = valid_body()
        body["request"]["audio"] = "/tmp/utterance.wav"
        response = run_task(mock_tasks, body)
        assert response.status_code == 400
        assert "one of audio or audio_base64" in response.json()["error"]["message"]

    def test_rejected_requests_are_still_recorded(self, mock_tasks):
        run_task(mock_tasks, {"model": "qwen_audio_jev"})
        assert len(JEV_TASK_REQUESTS) == 1
