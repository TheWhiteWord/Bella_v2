"""Unit tests for src/inference/remote_tts.py (remote TTS client)."""
import asyncio
import base64
import io
import json
import wave

import httpx
import pytest

from src.inference.remote_tts import (
    RemoteTTS,
    split_text_into_chunks,
    wav_to_pcm,
)


def make_wav(rate=24000, samples=480) -> bytes:
    """Build a small valid WAV file in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x01\x00" * samples)
    return buf.getvalue()


def make_tts(transport):
    return RemoteTTS(
        model="pocket_tts",
        voice="alba",
        sample_rate=24000,
        transport=transport,
    )


# ----------------------------------------------------------------------
# Text chunking
# ----------------------------------------------------------------------

def test_split_single_sentence_short():
    chunks = split_text_into_chunks("Hi there.")
    assert chunks == ["Hi there."]


def test_split_merges_short_segments():
    text = "Hi. Ok! Sure?"
    chunks = split_text_into_chunks(text)
    # All three segments are below the minimum length and merge into one chunk
    assert chunks == ["Hi. Ok! Sure?"]


def test_split_long_sentences_stay_separate():
    text = (
        "This first sentence is deliberately long enough to stand on its own as one chunk. "
        "And here comes a second sentence that is also comfortably above the chunk threshold."
    )
    chunks = split_text_into_chunks(text)
    assert len(chunks) == 2


def test_split_no_punctuation():
    assert split_text_into_chunks("no punctuation here") == ["no punctuation here"]


def test_split_empty():
    assert split_text_into_chunks("") == []


# ----------------------------------------------------------------------
# WAV decoding
# ----------------------------------------------------------------------

def test_wav_to_pcm():
    wav_bytes = make_wav(rate=16000, samples=100)
    rate, pcm = wav_to_pcm(wav_bytes)
    assert rate == 16000
    assert pcm == b"\x01\x00" * 100


# ----------------------------------------------------------------------
# Request payload
# ----------------------------------------------------------------------

def test_payload_stream_vs_whole_file():
    tts = make_tts(transport=None)
    streamed = tts._speech_payload("hello", stream=True)
    assert streamed == {"model": "pocket_tts", "input": "hello",
                        "voice": "alba", "stream_format": "sse"}
    whole = tts._speech_payload("hello", stream=False)
    assert whole == {"model": "pocket_tts", "input": "hello",
                     "voice": "alba", "response_format": "wav"}


# ----------------------------------------------------------------------
# Synthesis transports (mocked HTTP)
# ----------------------------------------------------------------------

def sse_stream_json(pcm_chunks):
    """Build an SSE body matching the audio.cpp wire format:
    JSON speech.audio.delta events with base64 PCM in an "audio" field."""
    lines = []
    for pcm in pcm_chunks:
        lines.append(json.dumps({
            "type": "speech.audio.delta",
            "audio": base64.b64encode(pcm).decode(),
        }))
        lines.append("")
    lines.append(json.dumps({"type": "speech.audio.done", "timing": {"ttft_ms": 42.0}}))
    lines.append("[DONE]")
    return ("\n".join("data: " + l for l in lines) + "\n").encode()


def sse_stream_raw(pcm_chunks):
    """Build an SSE body with "event:" name lines and raw base64 payloads
    (the format other servers may use)."""
    lines = []
    for pcm in pcm_chunks:
        lines.append("event: speech.audio.delta")
        lines.append(f"data: {base64.b64encode(pcm).decode()}")
        lines.append("")
    lines.append("data: [DONE]")
    lines.append("")
    return "\n".join(lines).encode()


@pytest.mark.asyncio
async def test_sse_streaming_json_events():
    """The real audio.cpp wire format: each delta is enqueued as it arrives."""
    pcm_chunks = [b"\x00\x01" * 12000, b"\x00\x01" * 12000, b"\x00\x01" * 10]
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_stream_json(pcm_chunks),
        )

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    assert requests[0]["stream_format"] == "sse"
    assert requests[0]["voice"] == "alba"
    # One queue item per delta, in order, at the configured sample rate
    queued = [tts._playback_queue.get_nowait() for _ in range(3)]
    assert [rate for rate, _ in queued] == [24000, 24000, 24000]
    assert b"".join(pcm for _, pcm in queued) == b"".join(pcm_chunks)


@pytest.mark.asyncio
async def test_sse_streaming_raw_base64_events():
    """Tolerated alternative wire format: event: lines + raw base64 data."""
    pcm_chunks = [b"\x00\x01" * 100, b"\x00\x01" * 100]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_stream_raw(pcm_chunks),
        )

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    queued = [tts._playback_queue.get_nowait() for _ in range(2)]
    assert b"".join(pcm for _, pcm in queued) == b"".join(pcm_chunks)


@pytest.mark.asyncio
async def test_sse_ignores_non_audio_events():
    """JSON events that are not audio deltas are skipped without decoding."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = ("\n".join([
            'data: {"type": "speech.started"}',
            "",
            'data: {"type": "speech.audio.delta", "audio": "' +
            base64.b64encode(b"\x00\x01" * 50).decode() + '"}',
            "",
            'data: {"type": "speech.audio.done", "timing": {"ttft_ms": 42.0}}',
            "",
        ]) + "\n").encode()
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              content=body)

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    rate, pcm = tts._playback_queue.get_nowait()
    assert pcm == b"\x00\x01" * 50
    assert tts._playback_queue.empty()


@pytest.mark.asyncio
async def test_whole_file_wav_response():
    wav_bytes = make_wav(rate=24000, samples=50)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "audio/wav"},
                              content=wav_bytes)

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=False)

    rate, pcm = tts._playback_queue.get_nowait()
    assert rate == 24000
    assert pcm == b"\x01\x00" * 50


@pytest.mark.asyncio
async def test_stream_format_rejected_falls_back_to_whole_file():
    wav_bytes = make_wav(rate=24000, samples=50)
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "stream_format" in body:
            return httpx.Response(
                400,
                json={"error": {"message": "Unrecognized request argument: stream_format"}},
            )
        return httpx.Response(200, headers={"content-type": "audio/wav"},
                              content=wav_bytes)

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    assert len(bodies) == 2
    assert bodies[0].get("stream_format") == "sse"
    assert "stream_format" not in bodies[1]
    assert bodies[1]["response_format"] == "wav"
    rate, pcm = tts._playback_queue.get_nowait()
    assert pcm == b"\x01\x00" * 50


@pytest.mark.asyncio
async def test_generate_speech_chunks_and_enqueues():
    wav_bytes = make_wav(rate=24000, samples=50)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "stream_format" not in body
        return httpx.Response(200, headers={"content-type": "audio/wav"},
                              content=wav_bytes)

    tts = make_tts(httpx.MockTransport(handler))
    # stream=False -> single request for the whole text
    await tts.generate_speech("Hello there, this is a test.", stream=False)
    assert tts._playback_queue.qsize() == 1
    # generate_speech started the playback worker; shut it down so the
    # event loop can close.
    await tts.shutdown()


@pytest.mark.asyncio
async def test_streaming_unsupported_model_falls_back_to_whole_file():
    """audio.cpp models configured without mode=streaming answer the SSE
    request with HTTP 500; the client must retry whole-file."""
    wav_bytes = make_wav(rate=24000, samples=50)
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("stream_format"):
            return httpx.Response(
                500,
                json={"error": {"message": "speech streaming requires a model "
                                           "configured with mode=streaming"}},
            )
        return httpx.Response(200, headers={"content-type": "audio/wav"},
                              content=wav_bytes)

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    assert len(bodies) == 2
    assert "stream_format" not in bodies[1]
    _, pcm = tts._playback_queue.get_nowait()
    assert pcm == b"\x01\x00" * 50
