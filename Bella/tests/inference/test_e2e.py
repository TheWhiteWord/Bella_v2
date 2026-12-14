"""End-to-end tests of Bella's remote clients against a live mock endpoint.

Unlike the unit tests (which mock HTTP at the transport level), these tests
run real HTTP round-trips against an in-process mock server that mimics the
OpenAI-compatible wire format (see mock_endpoint.py). Everything runs
offline and deterministically.
"""
import wave

import pytest

from mock_endpoint import SAMPLE_RATE, MockEndpoint, tone_pcm

from src.inference import config
from src.inference.remote_stt import transcribe_audio
from src.inference.remote_tts import RemoteTTS

pytestmark = pytest.mark.asyncio


@pytest.fixture()
def mock_env(monkeypatch):
    """A running mock endpoint wired into the endpoint configuration.

    The config module reads environment variables at call time, so
    monkeypatched values take effect for everything under test.
    """
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_BASE_URL", server.base_url)
    monkeypatch.setenv("BELLA_CHAT_MODEL", "mock-chat")
    monkeypatch.setenv("BELLA_TTS_MODEL", "pocket_tts")
    monkeypatch.setenv("BELLA_TTS_VOICE", "alba")
    monkeypatch.setenv("BELLA_STT_MODEL", "qwen3_asr")
    yield server
    server.stop()


def make_clip(path):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x01\x00" * 1600)  # 100 ms of "audio"


async def test_discovery(mock_env):
    models = [m["id"] for m in await config.list_models()]
    assert models == ["mock-chat", "pocket_tts", "qwen3_asr"]

    voices = await config.list_voices("pocket_tts")
    assert voices == ["alba", "anna", "bella"]


async def test_tts_check_validates_model_and_voice(mock_env):
    tts = RemoteTTS(sink_name="mock-sink")
    await tts.check()
    await tts.shutdown()

    with pytest.raises(ValueError, match="not available"):
        await RemoteTTS(model="not-a-model", voice="alba",
                        sink_name="mock-sink").check()

    with pytest.raises(ValueError, match="not available"):
        await RemoteTTS(model="pocket_tts", voice="nope",
                        sink_name="mock-sink").check()


async def test_streaming_synthesis(mock_env):
    tts = RemoteTTS(sink_name="mock-sink")
    await tts._synthesize_chunk("Hello from the mock endpoint.", stream=True)
    # The mock streams two deltas; each is enqueued as it arrives
    pieces = [tts._playback_queue.get_nowait() for _ in range(2)]
    assert {rate for rate, _ in pieces} == {SAMPLE_RATE}
    assert b"".join(pcm for _, pcm in pieces) == tone_pcm()
    assert tts._playback_queue.empty()
    await tts.shutdown()


async def test_whole_file_synthesis(mock_env):
    tts = RemoteTTS(sink_name="mock-sink")
    await tts._synthesize_chunk("Hello again.", stream=False)
    rate, pcm = tts._playback_queue.get_nowait()
    assert rate == SAMPLE_RATE
    assert pcm == tone_pcm()
    await tts.shutdown()


async def test_chunked_generation(mock_env):
    tts = RemoteTTS(sink_name="mock-sink")
    calls = []
    original = tts._synthesize_chunk

    async def counting_chunk(text, stream=True):
        calls.append(text)
        return await original(text, stream=stream)

    tts._synthesize_chunk = counting_chunk
    await tts.generate_speech(
        "One sentence here that is long enough on its own. "
        "And a second sentence that is also long enough to stand alone.",
        stream=True)
    assert len(calls) == 2
    await tts.shutdown()


async def test_transcription(mock_env, tmp_path):
    clip = tmp_path / "clip.wav"
    make_clip(clip)
    text = await transcribe_audio(str(clip))
    assert text == "mock transcription of the recording"
