"""End-to-end smoke test of Bella's remote clients against a live mock endpoint.

Exercises real HTTP round-trips (no MockTransport): discovery, validation,
SSE streaming synthesis, whole-file synthesis and transcription.

Run (from the repo root):
    .venv/bin/python Bella/tests/inference/smoke_e2e.py
with the mock endpoint already running on 127.0.0.1:18080.
"""
import asyncio
import io
import os
import sys
import wave

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.inference import config
from src.inference.remote_stt import transcribe_audio
from src.inference.remote_tts import RemoteTTS

BASE = "http://127.0.0.1:18080/v1"


def make_clip(path):
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x01\x00" * 1600)  # 100 ms of "audio"


async def main():
    os.environ["BELLA_BASE_URL"] = BASE
    os.environ["BELLA_CHAT_MODEL"] = "mock-chat"
    os.environ["BELLA_TTS_MODEL"] = "pocket_tts"
    os.environ["BELLA_TTS_VOICE"] = "alba"
    os.environ["BELLA_STT_MODEL"] = "qwen3_asr"

    # 1. Discovery
    models = [m["id"] for m in await config.list_models()]
    assert models == ["mock-chat", "pocket_tts", "qwen3_asr"], models
    print(f"discovery OK: {models}")

    voices = await config.list_voices("pocket_tts")
    assert voices == ["alba", "anna", "bella"], voices
    print(f"voices OK: {voices}")

    # 2. TTS validation (good and bad model/voice)
    tts = RemoteTTS(sink_name="mock-sink")
    await tts.check()
    print("tts check OK")

    bad = RemoteTTS(model="not-a-model", voice="alba", sink_name="mock-sink")
    try:
        await bad.check()
        raise AssertionError("bad model should have failed check()")
    except ValueError as e:
        assert "not available" in str(e)
        print(f"tts check rejects unknown model OK")

    bad_voice = RemoteTTS(model="pocket_tts", voice="nope", sink_name="mock-sink")
    try:
        await bad_voice.check()
        raise AssertionError("bad voice should have failed check()")
    except ValueError as e:
        assert "not available" in str(e)
        print("tts check rejects unknown voice OK")

    # 3. SSE streaming synthesis (no playback worker: inspect the queue)
    await tts._synthesize_chunk("Hello from the mock endpoint.", stream=True)
    rate, pcm = tts._playback_queue.get_nowait()
    assert rate == 24000, rate
    assert len(pcm) == int(24000 * 0.2) * 2, len(pcm)
    print(f"streaming synthesis OK: {len(pcm)} bytes of PCM @ {rate} Hz")

    # 4. Whole-file synthesis
    await tts._synthesize_chunk("Hello again.", stream=False)
    rate2, pcm2 = tts._playback_queue.get_nowait()
    assert rate2 == 24000
    print(f"whole-file synthesis OK: {len(pcm2)} bytes of PCM @ {rate2} Hz")

    # 5. Chunked generation issues one synthesis request per chunk
    calls = []
    original = tts._synthesize_chunk

    async def counting_chunk(text, stream=True):
        calls.append(text)
        return await original(text, stream=stream)

    tts._synthesize_chunk = counting_chunk
    await tts.generate_speech(
        "One sentence here that is long enough on its own. "
        "And a second sentence that is also long enough to stand alone.", stream=True)
    assert len(calls) == 2, calls
    print(f"chunked generation OK: {len(calls)} synthesis requests ({[c[:20] for c in calls]})")
    # The playback worker consumes the queue as it plays; just make sure
    # shutdown is clean.
    await tts.shutdown()
    print("tts shutdown OK")

    # 6. Transcription round-trip
    clip = "/tmp/bella_smoke_clip.wav"
    make_clip(clip)
    text = await transcribe_audio(clip)
    assert text == "mock transcription of the recording", text
    print("transcription OK")

    print("\nALL E2E CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
