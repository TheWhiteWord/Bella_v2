"""Client for Qwen-Audio-Jev audio decision requests (task cls).

Jev-Tiny answers questions about audio as probabilities
(decision_type "noul" -> P(true)). On the plane it is served by
audiocpp_server behind llama-swap at /upstream/qwen_audio_jev/v1/tasks/
run, and the wire is NOT OpenAI-compatible (the answer arrives as a
custom_schema_output, not text) — this module is its only speaker, so
every consumer (EOU endpointing, barge-in detection, the evaluation
harness) shares one transport pinned by tests.

Transport only: encode, POST, parse, raise. No policy — thresholds,
fallbacks and question texts belong to the callers.
"""
import base64
import io
import wave
from dataclasses import dataclass

import httpx
import numpy as np

from . import config

# The model id registered on the plane; audiocpp_server requires it as
# a top-level key on every tasks/run request.
JEV_MODEL = "qwen_audio_jev"

# The custom schema the server stamps on decision responses; anything
# else is a wire change that must surface as an error, not a silent
# misparse.
DECISION_SCHEMA = "qwen_audio_jev.decision.v1"

# The single question id this client asks per request; the answer is
# looked up under the same key.
QUESTION_ID = "q1"

# Decision audio: the model converts to mono 16 kHz internally; send it
# exactly that so the server does no resampling.
AUDIO_SAMPLE_RATE = 16000


class JevClientError(RuntimeError):
    """A decision request could not be made or its response is bad."""


@dataclass
class JevDecision:
    """One noul decision: P(true) and the server-measured wall time."""
    p_true: float
    wall_ms: float


def _encode_audio_base64(audio) -> str:
    """Encode int16 mono 16 kHz audio to a base64 WAV string.

    Accepts a 1-D int16 ndarray (the recorder's buffer frames) or raw
    int16 PCM bytes. The encoding is plain base64 of a WAV container —
    NOT a data: URI; the server's decoder does not strip prefixes.
    """
    if isinstance(audio, np.ndarray):
        if audio.dtype != np.int16 or audio.ndim != 1:
            raise JevClientError(
                "audio must be a 1-D int16 ndarray (mono 16 kHz) "
                "or raw int16 PCM bytes"
            )
        samples = audio
    elif isinstance(audio, (bytes, bytearray)):
        if len(audio) % 2:
            raise JevClientError(
                "raw audio bytes must be int16 PCM (an even byte count)"
            )
        samples = np.frombuffer(bytes(audio), dtype=np.int16)
    else:
        raise JevClientError(
            "audio must be a 1-D int16 ndarray (mono 16 kHz) "
            "or raw int16 PCM bytes"
        )
    if samples.size == 0:
        raise JevClientError("audio must contain samples")

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(AUDIO_SAMPLE_RATE)
        wf.writeframes(samples.tobytes())
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _parse_decision(body: dict) -> JevDecision:
    """Extract P(true) and wall_ms from a tasks/run response body.

    The answer lives at custom_schema_output.data.answers[question_id]
    — a nested path it is easy to get wrong, so the parse is strict:
    a missing field, a wrong schema, or a non-numeric probability is a
    JevClientError, never a silent default.
    """
    try:
        schema_output = body["custom_schema_output"]
        if schema_output.get("schema") != DECISION_SCHEMA:
            raise JevClientError(
                f"unexpected decision schema {schema_output.get('schema')!r}; "
                f"expected {DECISION_SCHEMA!r}"
            )
        answer = schema_output["data"]["answers"][QUESTION_ID]
        p_true = float(answer["noul"])
        wall_ms = float(body["timing"]["wall_ms"])
    except KeyError as e:
        raise JevClientError(f"decision response is missing field {e}") from e
    except (TypeError, ValueError) as e:
        raise JevClientError(f"decision response has a malformed field: {e}") from e
    if not 0.0 <= p_true <= 1.0:
        raise JevClientError(f"probability out of range: {p_true}")
    return JevDecision(p_true=p_true, wall_ms=wall_ms)


async def _post(url: str, payload: dict, timeout: float) -> dict:
    """POST one decision request and return the parsed response body.

    The seam tests patch to simulate server-side failures that the mock
    cannot produce (malformed bodies, wrong schemas). A fresh
    AsyncClient per call: decisions are occasional (a few per turn),
    so a pooled client would only add lifecycle to manage.
    """
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        return response.json()


async def decide(
    audio,
    question: str,
    decision_type: str = "noul",
    timeout: float = 0.5,
) -> JevDecision:
    """Ask Jev one question about one piece of audio.

    Args:
        audio: 1-D int16 ndarray (mono 16 kHz) or raw int16 PCM bytes.
        question: The question to answer about the audio (request.text).
        decision_type: "noul" (P(true)) — the only mode this client
            parses; other modes' answers have different shapes.
        timeout: HTTP timeout for the whole request.

    Returns:
        JevDecision with p_true (P(true)) and wall_ms (server-measured).

    Raises:
        JevClientError: bad audio, empty question, or an unparseable
            response. httpx errors propagate for transport failures
            (unreachable endpoint, non-200, timeout) — callers own the
            fallback policy.
    """
    if not question or not question.strip():
        raise JevClientError("question must not be empty")
    payload = {
        "model": JEV_MODEL,
        "request": {
            "audio_base64": _encode_audio_base64(audio),
            "text": question,
            # Option values arrive as strings on the server side; JSON
            # strings pass through, so "noul" is the right wire form.
            "options": {
                "decision_type": decision_type,
                "question_id": QUESTION_ID,
            },
        },
    }
    body = await _post(config.jev_tasks_url(), payload, timeout)
    return _parse_decision(body)
