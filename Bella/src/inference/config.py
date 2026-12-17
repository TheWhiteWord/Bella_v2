"""Endpoint configuration for remote inference services.

Bella does not manage inference. All models (chat, TTS, STT) are served by
external OpenAI-compatible endpoints (e.g. llama-swap fronting llama.cpp and
audio.cpp servers). This module resolves which endpoints to talk to and which
models/voices to request, from environment variables loaded via .env.

Environment variables:
    BELLA_BASE_URL          Default base URL for all services (OpenAI-compatible,
                            e.g. http://localhost:8080/v1)
    BELLA_CHAT_BASE_URL     Optional per-service override for the chat endpoint
    BELLA_TTS_BASE_URL      Optional per-service override for the TTS endpoint
    BELLA_STT_BASE_URL      Optional per-service override for the STT endpoint
    BELLA_JEV_BASE_URL      Optional full base URL for the Jev decision route
                            (tests and planes serving /v1/tasks/run directly);
                            default derives from the plane root: llama-swap
                            fronts upstream models at {root}/upstream/<id>/v1
    BELLA_KEV_BASE_URL      Optional full base URL for the Kev decision route
                            (tests and planes serving /v1/systemone directly);
                            default derives from the plane root the same way
    BELLA_CHAT_MODEL        Model id used for chat completions
    BELLA_CHAT_EFFORT       Reasoning effort for chat requests (see chat_effort)
    BELLA_CHAT_REASONING_BUDGET  Max thinking tokens when reasoning is on
                            (see chat_reasoning_budget; llama.cpp's
                            reasoning_budget_tokens)
    BELLA_STREAM_CHAT       Stream chat tokens to TTS sentence-by-sentence (default
                            ON; "0"/"false"/"off" disables it — reverting streaming
                            is a config change, not a code change)
    BELLA_EOU               Jev end-of-utterance decisions replace the fixed
                            BELLA_TURN_SILENCE timer (default ON; falls back to
                            the timer when the decision endpoint is unreachable;
                            "0"/"false"/"off"/"no" reverts to the timer)
    BELLA_BARGE_IN          Keep the microphone live while Bella speaks and
                            interrupt playback on user speech (default ON;
                            "0"/"false"/"off"/"no" reverts to the paused mic)
    BELLA_TTS_MODEL         Model id used for speech synthesis
    BELLA_TTS_VOICE         Voice name requested from the TTS endpoint
    BELLA_TTS_SAMPLE_RATE   Sample rate (Hz) of streamed TTS PCM audio
    BELLA_STT_MODEL         Model id used for transcription

Model ids must match ids exposed by the endpoint's /v1/models listing.
"""
import os
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_PATH = _PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=_ENV_PATH, override=True)

DEFAULT_BASE_URL = "http://localhost:8080/v1"
DEFAULT_TTS_SAMPLE_RATE = 24000

SERVICES = ("chat", "tts", "stt")


def _clean(url: str) -> str:
    """Strip whitespace and any trailing slash from a URL."""
    return url.strip().rstrip("/")


def base_url(service: Optional[str] = None) -> str:
    """Resolve the base URL for a service.

    Args:
        service: One of "chat", "tts", "stt", or None for the shared default.

    Returns:
        Base URL without trailing slash, e.g. "http://localhost:8080/v1".
    """
    if service:
        override = os.getenv(f"BELLA_{service.upper()}_BASE_URL")
        if override:
            return _clean(override)
    return _clean(os.getenv("BELLA_BASE_URL", DEFAULT_BASE_URL))


def chat_model() -> Optional[str]:
    """Configured chat model id, or None if not set."""
    value = os.getenv("BELLA_CHAT_MODEL")
    return value.strip() if value and value.strip() else None


def chat_effort() -> Optional[str]:
    """Reasoning effort sent with chat requests.

    "none" disables the model's thinking mode for snappy voice responses
    (the default); "low"/"medium"/"xhigh" select graded thinking where the
    model supports it. None, "" or "on"/"auto" omit the field entirely, so
    the model uses its own default (thinking on).

    Returns:
        Effort string to send, or None to omit the field.
    """
    value = os.getenv("BELLA_CHAT_EFFORT", "none")
    if not value or value.strip().lower() in ("on", "auto"):
        return None
    return value.strip().lower()


def chat_reasoning_budget() -> Optional[int]:
    """Reasoning budget (max thinking tokens) sent with chat requests.

    Only meaningful when thinking is ON (BELLA_CHAT_EFFORT unset/""/"on"/
    "auto"): the endpoint caps the model's reasoning at this many tokens
    and then forces the thinking end-tag, so a voice reply keeps a
    bounded time-to-first-word instead of an open-ended think. The value
    travels as llama.cpp's `reasoning_budget_tokens` request field
    (llama.cpp semantics: -1 = no budget; on expiry the end tag is
    forced, optionally with a wrap-up message the server injects).

    Measured on Qwen3_8B (Q4_K_M): a 64-token budget adds roughly 0.3 s
    over thinking-off on a conversational prompt; an uncapped think
    runs to the token limit.

    Returns:
        Budget token count to send, or None to omit the field (no
        budget: the model thinks as long as its template default does).
        Invalid values are treated as unset rather than crashing the
        voice loop.
    """
    value = os.getenv("BELLA_CHAT_REASONING_BUDGET")
    if not value or not value.strip():
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def stream_chat() -> bool:
    """Whether chat responses stream to TTS sentence-by-sentence.

    Default ON: the streaming pipeline speaks each completed sentence
    while the response is still being generated, so long answers start
    playing after roughly the first sentence. Setting BELLA_STREAM_CHAT
    to a falsy value ("0", "false", "off", "no" — case-insensitive)
    reverts to waiting for the full response — a config change, not a
    code change, the same containment philosophy as the planned
    BELLA_BARGE_IN flag.

    Returns:
        True when streaming chat is enabled (the default).
    """
    value = os.getenv("BELLA_STREAM_CHAT")
    if value is None or not value.strip():
        return True
    return value.strip().lower() not in ("0", "false", "off", "no")


def eou() -> bool:
    """Whether Jev end-of-utterance decisions decide turn ends.

    Default ON: with BELLA_EOU unset (or blank) Jev owns turn commits
    and the fixed BELLA_TURN_SILENCE timer is its fallback (used when
    the decision endpoint is unreachable). "0"/"false"/"off"/"no"
    (case-insensitive) revert to the timer alone. Reverting is a
    config change, not a code change.

    Returns:
        True when Jev EOU endpointing is enabled (the default).
    """
    value = os.getenv("BELLA_EOU")
    if value is None or not value.strip():
        return True
    return value.strip().lower() not in ("0", "false", "off", "no")


def barge_in() -> bool:
    """Whether the user can interrupt Bella's playback with speech.

    Default ON: with BELLA_BARGE_IN unset (or blank) the microphone
    stays live during Bella's turn and user speech interrupts
    playback. "0"/"false"/"off"/"no" (case-insensitive) revert to
    pausing the recorder while she thinks and speaks. Reverting is a
    config change, not a code change.

    Returns:
        True when barge-in is enabled (the default).
    """
    value = os.getenv("BELLA_BARGE_IN")
    if value is None or not value.strip():
        return True
    return value.strip().lower() not in ("0", "false", "off", "no")


def tts_model() -> Optional[str]:
    """Configured TTS model id, or None if not set."""
    value = os.getenv("BELLA_TTS_MODEL")
    return value.strip() if value and value.strip() else None


def tts_voice() -> Optional[str]:
    """Configured TTS voice name, or None if not set."""
    value = os.getenv("BELLA_TTS_VOICE")
    return value.strip() if value and value.strip() else None


def tts_sample_rate() -> int:
    """Sample rate (Hz) of PCM audio produced by the TTS endpoint."""
    try:
        rate = int(os.getenv("BELLA_TTS_SAMPLE_RATE", str(DEFAULT_TTS_SAMPLE_RATE)))
        if rate <= 0:
            raise ValueError
    except ValueError:
        return DEFAULT_TTS_SAMPLE_RATE
    return rate


def stt_model() -> Optional[str]:
    """Configured STT model id, or None if not set."""
    value = os.getenv("BELLA_STT_MODEL")
    return value.strip() if value and value.strip() else None


def jev_tasks_url() -> str:
    """Resolve the full URL of the Jev decision route (/v1/tasks/run).

    BELLA_JEV_BASE_URL overrides the whole base (trailing "/v1" style
    accepted; the route is appended) — for tests against a mock that
    serves the route directly, and for planes that expose it without
    the upstream prefix. The default derives from the plane root:
    llama-swap fronts upstream models at {root}/upstream/<model-id>/v1,
    where root is BELLA_BASE_URL without its "/v1" suffix.

    Returns:
        Absolute URL of the tasks/run route for qwen_audio_jev.
    """
    override = os.getenv("BELLA_JEV_BASE_URL")
    if override:
        return _clean(override) + "/tasks/run"
    root = _clean(os.getenv("BELLA_BASE_URL", DEFAULT_BASE_URL))
    suffix = "/v1"
    if root.endswith(suffix):
        root = root[: -len(suffix)]
    return root + "/upstream/qwen_audio_jev" + suffix + "/tasks/run"


def kev_systemone_url() -> str:
    """Resolve the full URL of the Kev decision route (/v1/systemone).

    Kev is a TEXT decision model (Kev-4B, served by llama.cpp's native
    TypeSafe-compatible System One route) used by the evaluation
    harness as the text-based first-stage judge; the app's audio
    decisions (EOU, barge-in) stay on the Jev route above.

    BELLA_KEV_BASE_URL overrides the whole base (trailing "/v1" style
    accepted; the route is appended) — for tests against a mock that
    serves the route directly. The default derives from the plane
    root: llama-swap fronts upstream models at
    {root}/upstream/<model-id>/v1.

    Returns:
        Absolute URL of the /v1/systemone route for kev_4b.
    """
    override = os.getenv("BELLA_KEV_BASE_URL")
    if override:
        return _clean(override) + "/systemone"
    root = _clean(os.getenv("BELLA_BASE_URL", DEFAULT_BASE_URL))
    suffix = "/v1"
    if root.endswith(suffix):
        root = root[: -len(suffix)]
    return root + "/upstream/kev_4b" + suffix + "/systemone"


async def list_models(service: Optional[str] = None) -> List[dict]:
    """List models available on an endpoint via GET /v1/models.

    Args:
        service: Service whose base URL to query, or None for the shared default.

    Returns:
        List of model objects (each at least carries an "id" key), empty on
        connection failure.
    """
    import httpx

    url = base_url(service) + "/models"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            payload = response.json()
        data = payload.get("data", payload) if isinstance(payload, dict) else payload
        return data if isinstance(data, list) else []
    except Exception as e:
        raise ConnectionError(
            f"Could not list models from {url}: {e}. "
            f"Is the inference endpoint running and reachable?"
        ) from e


async def model_ids(service: Optional[str] = None) -> List[str]:
    """Ids of all models available on an endpoint, empty on failure."""
    try:
        return [m.get("id") for m in await list_models(service) if m.get("id")]
    except ConnectionError:
        return []


async def list_voices(tts_model_id: str, service: Optional[str] = None) -> List[str]:
    """List voices exposed by the TTS endpoint via GET /v1/audio/voices.

    Args:
        tts_model_id: Model id whose voices to list.
        service: Service whose base URL to query, or None for the shared default.

    Returns:
        Sorted list of voice names, empty on failure.
    """
    import httpx

    url = f"{base_url(service)}/audio/voices"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, params={"model": tts_model_id})
            response.raise_for_status()
            payload = response.json()
        voices = payload.get("voices", []) if isinstance(payload, dict) else []
        return sorted(v for v in voices if isinstance(v, str))
    except Exception:
        # Voice listing is a nicety; endpoints without the route still work
        # with a configured voice name.
        return []
