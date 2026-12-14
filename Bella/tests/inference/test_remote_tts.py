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

def sse_stream(pcm_chunks):
    """Build an SSE body of speech.audio.delta events."""
    lines = []
    for pcm in pcm_chunks:
        lines.append("event: speech.audio.delta")
        lines.append(f"data: {base64.b64encode(pcm).decode()}")
        lines.append("")
    lines.append("data: [DONE]")
    lines.append("")
    return "\n".join(lines).encode()


@pytest.mark.asyncio
async def test_sse_streaming_enqueues_deltas():
    # Deltas at or above the flush threshold (24000 bytes) are each handed to
    # the playback queue as they arrive; a short tail is flushed at the end.
    pcm_chunks = [b"\x00\x01" * 12000, b"\x00\x01" * 12000, b"\x00\x01" * 10]
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse_stream(pcm_chunks),
        )

    tts = make_tts(httpx.MockTransport(handler))
    await tts._synthesize_chunk("hello world", stream=True)

    assert requests[0]["stream_format"] == "sse"
    assert requests[0]["voice"] == "alba"
    queued = [tts._playback_queue.get_nowait() for _ in range(3)]
    # Bounded handoff: two full pieces plus the tail
    assert len(queued) == 3
    rates = {rate for rate, _ in queued}
    assert rates == {24000}
    total = b"".join(pcm for _, pcm in queued)
    assert total == b"".join(pcm_chunks)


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
