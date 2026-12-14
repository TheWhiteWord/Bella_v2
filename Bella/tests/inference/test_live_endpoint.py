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
