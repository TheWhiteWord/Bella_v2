"""Unit tests for src/inference/remote_stt.py (remote STT client)."""
import wave

import httpx
import pytest

from src.inference.remote_stt import transcribe_audio


def make_wav_file(tmp_path, rate=16000, samples=100):
    path = tmp_path / "clip.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x01\x00" * samples)
    return str(path)


@pytest.mark.asyncio
async def test_transcribe_returns_text(tmp_path):
    audio_file = make_wav_file(tmp_path)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["content_type"] = request.headers.get("content-type", "")
        body = request.content
        seen["has_model"] = b'name="model"' in body and b"qwen3_asr" in body
        seen["has_file"] = b'filename="clip.wav"' in body
        return httpx.Response(200, json={"text": "  hello world  "})

    text = await transcribe_audio(audio_file, model="qwen3_asr",
                                  transport=httpx.MockTransport(handler))

    assert text == "hello world"
    assert seen["url"].endswith("/v1/audio/transcriptions")
    assert "multipart/form-data" in seen["content_type"]
    assert seen["has_model"]
    assert seen["has_file"]


@pytest.mark.asyncio
async def test_transcribe_server_error_returns_none(tmp_path):
    audio_file = make_wav_file(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    text = await transcribe_audio(audio_file, model="qwen3_asr",
                                  transport=httpx.MockTransport(handler))
    assert text is None


@pytest.mark.asyncio
async def test_transcribe_connection_error_returns_none(tmp_path):
    audio_file = make_wav_file(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    text = await transcribe_audio(audio_file, model="qwen3_asr",
                                  transport=httpx.MockTransport(handler))
    assert text is None


@pytest.mark.asyncio
async def test_transcribe_missing_file_returns_none(tmp_path):
    text = await transcribe_audio(str(tmp_path / "does-not-exist.wav"),
                                  model="qwen3_asr", transport=httpx.MockTransport(
                                      lambda request: httpx.Response(200, json={})))
    assert text is None


@pytest.mark.asyncio
async def test_transcribe_without_model_returns_none(tmp_path, monkeypatch):
    monkeypatch.delenv("BELLA_STT_MODEL", raising=False)
    audio_file = make_wav_file(tmp_path)
    text = await transcribe_audio(audio_file, transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"text": "x"})))
    assert text is None
