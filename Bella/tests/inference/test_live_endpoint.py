"""Live tests against the real inference endpoint.

These tests validate that the endpoint configured in .env is actually
reachable and serves the configured models. They are deselected by default
(the mock-based suite runs offline); run them explicitly with:

    pytest -m live

They skip (rather than fail) when the endpoint is not running, so an idle
machine does not produce red test runs.
"""
import logging
import time

import httpx
import pytest

from src.inference import config
from src.llm.llama_client import generate

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 3.0


def _endpoint_reachable() -> bool:
    try:
        response = httpx.get(f"{config.base_url('chat')}/models", timeout=CONNECT_TIMEOUT)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.live,
    pytest.mark.skipif(not _endpoint_reachable(),
                       reason=f"inference endpoint {config.base_url('chat')} is not reachable"),
]


async def test_configured_models_are_served():
    """Every model id configured in .env must appear in /v1/models."""
    available = await config.model_ids("chat")
    assert available, "endpoint returned no models"

    chat_model = config.chat_model()
    assert chat_model, "BELLA_CHAT_MODEL is not set"
    assert chat_model in available, (
        f"configured chat model '{chat_model}' not served by the endpoint; "
        f"available: {available}"
    )

    if config.tts_model():
        tts_models = await config.model_ids("tts")
        assert config.tts_model() in tts_models

    if config.stt_model():
        stt_models = await config.model_ids("stt")
        assert config.stt_model() in stt_models


async def test_chat_completion_latency():
    """One real completion through the app's own client, with latency logging."""
    model = config.chat_model()
    assert model, "BELLA_CHAT_MODEL is not set"

    start = time.perf_counter()
    response = await generate(
        prompt="Reply with exactly one word: hello",
        model=model,
        timeout=120.0,
    )
    elapsed = time.perf_counter() - start

    assert response, f"empty response from model '{model}'"
    assert not response.startswith("Error"), f"generation failed: {response}"
    logger.info("chat completion from '%s' in %.2fs: %s", model, elapsed, response)


async def test_jev_decision_live_smoke():
    """One real cls decision pair through the plane: wire end-to-end.

    Pins the client against the actual server (the offline suite pins
    it against the mock): the route resolves, the request is accepted,
    the response parses. Direction is NOT asserted: a synthetic tone
    is not speech, and Jev judges content — live it scored a sine tone
    BELOW digital silence. Discrimination is measured on real mic
    audio by the Spike C evaluation, not here.
    """
    import numpy as np

    from src.inference.jev_client import decide

    rate = 16000
    silence = np.zeros(rate // 2, dtype=np.int16)
    ramp = np.arange(rate // 2)
    tone = (10000 * np.sin(2 * np.pi * 220 * ramp / rate)).astype(np.int16)
    question = "Is anyone speaking in this audio?"

    quiet = await decide(silence, question)
    loud = await decide(tone, question)

    logger.info(
        "jev live smoke: silence p=%.3f (%.1f ms), tone p=%.3f (%.1f ms)",
        quiet.p_true, quiet.wall_ms, loud.p_true, loud.wall_ms,
    )
    assert 0.0 <= quiet.p_true <= 1.0
    assert 0.0 <= loud.p_true <= 1.0
