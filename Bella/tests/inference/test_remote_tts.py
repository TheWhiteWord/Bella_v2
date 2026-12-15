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
    StreamingSentenceChunker,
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


def test_split_decimals_stay_intact():
    text = "The price is 3.5 dollars per unit. That is cheap and fair."
    chunks = split_text_into_chunks(text)
    assert chunks == ["The price is 3.5 dollars per unit. That is cheap and fair."]


def test_split_decimals_in_long_sentences_stay_intact():
    text = (
        "It costs exactly 12.75 dollars at the store today. "
        "The next item is 0.5 kg of flour."
    )
    chunks = split_text_into_chunks(text)
    assert chunks == [
        "It costs exactly 12.75 dollars at the store today.",
        "The next item is 0.5 kg of flour.",
    ]


def test_split_versions_stay_intact():
    text = (
        "The build v1.2.3 is now considered stable and good. "
        "Everyone agreed on it."
    )
    chunks = split_text_into_chunks(text)
    assert chunks == [
        "The build v1.2.3 is now considered stable and good.",
        "Everyone agreed on it.",
    ]


def test_split_abbreviation_dr_keeps_sentence():
    text = "I saw Dr. Smith yesterday at the clinic downtown. He was great."
    chunks = split_text_into_chunks(text)
    assert chunks == [
        "I saw Dr. Smith yesterday at the clinic downtown.",
        "He was great.",
    ]


def test_split_abbreviation_eg_keeps_sentence():
    text = (
        "This works, e.g. with small numbers like these ones. "
        "It also handles lists, e.g. bullets in text."
    )
    chunks = split_text_into_chunks(text)
    assert chunks == [
        "This works, e.g. with small numbers like these ones.",
        "It also handles lists, e.g. bullets in text.",
    ]


def test_split_ellipsis_run_stays_attached():
    text = "Wait... what happened here exactly now? I do not know the answer."
    chunks = split_text_into_chunks(text)
    assert chunks == [
        "Wait... what happened here exactly now?",
        "I do not know the answer.",
    ]


def test_split_closing_quote_joins_sentence():
    text = 'He said "Stop that." Then he left the room quickly ok.'
    chunks = split_text_into_chunks(text)
    assert chunks == ['He said "Stop that." Then he left the room quickly ok.']


def test_split_no_whitespace_after_period_never_splits():
    text = "Hello.World this is a test of the chunker."
    assert split_text_into_chunks(text) == [text]


def test_split_long_unpunctuated_clause_gets_capped():
    text = " ".join(["word"] * 60)  # 300 chars, no punctuation
    chunks = split_text_into_chunks(text)
    assert len(chunks) == 2
    assert all(len(chunk) <= 250 for chunk in chunks)
    assert all(len(chunk) >= 35 for chunk in chunks)
    assert " ".join(chunks) == text


def test_split_cap_cut_prefers_comma_over_word_boundary():
    text = "a" * 100 + ", " + "b" * 100 + " " + "c" * 97  # 300 chars
    chunks = split_text_into_chunks(text)
    assert chunks == ["a" * 100 + ",", "b" * 100 + " " + "c" * 97]


def test_split_cap_never_cuts_at_abbreviation():
    # The "e.g." period is a rejected boundary; the comma must win.
    text = "e.g. " + "a" * 96 + ", " + "b" * 150  # 253 chars, one segment
    chunks = split_text_into_chunks(text)
    assert chunks == ["e.g. " + "a" * 96 + ",", "b" * 150]


def test_split_cap_on_merged_buffer():
    short = "Hi there friend."  # 17 chars, below min_length
    long_segment = "b" * 240  # fits alone, but merged with short it overshoots
    text = short + " " + long_segment
    chunks = split_text_into_chunks(text)
    assert chunks == [short, long_segment]


def test_split_fitting_chunk_never_cut():
    text = (
        "This text has no sentence terminators at all, just a comma, "
        "and it fits well under the cap limit of the chunker here."
    )
    assert split_text_into_chunks(text) == [text]


def test_split_huge_single_token_hard_split():
    text = "x" * 300
    chunks = split_text_into_chunks(text)
    assert [len(chunk) for chunk in chunks] == [250, 50]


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


# ----------------------------------------------------------------------
# StreamingSentenceChunker: parity with the batch function
# ----------------------------------------------------------------------

CORPUS = [
    "Hi there.",
    "Hi. Ok! Sure?",
    (
        "This first sentence is deliberately long enough to stand on its own as one chunk. "
        "And here comes a second sentence that is also comfortably above the chunk threshold."
    ),
    "no punctuation here",
    "",
    "The price is 3.5 dollars per unit. That is cheap and fair.",
    "It costs exactly 12.75 dollars at the store today. The next item is 0.5 kg of flour.",
    "The build v1.2.3 is now considered stable and good. Everyone agreed on it.",
    "I saw Dr. Smith yesterday at the clinic downtown. He was great.",
    "This works, e.g. with small numbers like these ones. It also handles lists, e.g. bullets.",
    "Wait... what happened here exactly now? I do not know the answer.",
    'He said "Stop that." Then he left the room quickly ok.',
    "Hello.World this is a test of the chunker.",
    " ".join(["word"] * 60),  # 300 chars, no punctuation
    "x" * 300,  # single huge token
    "Hi there friend. " + "b" * 240,  # merged-buffer overshoot
    "Hi. How are you? I am fine thanks.",
    'duster to "dust" his bewildered face.\n\nMr. Grumbleswick was fine. ',
    "I saw Dr. Smith yesterday at the clinic downtown. He was great.",
    (
        "Sure thing. Let me think about what to say next for a while. "
        "Dr. Smith mentioned that the value is 3.5 times higher than before! "
        "That seems like a lot, e.g. compared to last year. "
        "I will get back to you with more details and numbers soon, ok?"
    ),
]

GRANULARITIES = [1, 3, 7, None]  # None = whole text as one delta


def _feed_deltas(chunker, pieces):
    out = []
    for piece in pieces:
        out.extend(chunker.feed(piece))
    out.extend(chunker.flush())
    return out


@pytest.mark.parametrize("granularity", GRANULARITIES, ids=lambda g: f"delta{g or 'all'}")
@pytest.mark.parametrize("text", CORPUS, ids=lambda t: (t[:32] or "empty") + "...")
def test_chunker_parity_with_batch(text, granularity):
    if granularity:
        pieces = [text[i : i + granularity] for i in range(0, len(text), granularity)]
    else:
        pieces = [text]
    assert _feed_deltas(StreamingSentenceChunker(), pieces) == split_text_into_chunks(text)


def test_chunker_holds_trailing_terminator_run():
    c = StreamingSentenceChunker()
    assert c.feed("The value is 3.") == []
    assert c.feed("5 more dollars.") == []
    assert c.flush() == ["The value is 3.5 more dollars."]


def test_chunker_holds_ellipsis_run_across_deltas():
    c = StreamingSentenceChunker()
    assert c.feed("Wait") == []
    assert c.feed("...") == []
    assert c.feed(" ok now what") == []
    assert c.flush() == ["Wait... ok now what"]


def test_chunker_trailing_question_emitted_by_flush_not_feed():
    c = StreamingSentenceChunker()
    assert c.feed("Ok. Sure?") == []
    assert c.flush() == ["Ok. Sure?"]


def test_chunker_300_char_clause_emitted_only_at_flush():
    text = " ".join(["word"] * 60)
    c = StreamingSentenceChunker()
    assert c.feed(text) == []
    assert c.flush() == split_text_into_chunks(text)


def test_chunker_empty_delta_is_noop():
    c = StreamingSentenceChunker()
    assert c.feed("") == []
    assert c.feed("Hi there.") == []
    assert c.flush() == ["Hi there."]


def test_chunker_feed_after_flush_raises():
    c = StreamingSentenceChunker()
    c.feed("done")
    c.flush()
    with pytest.raises(RuntimeError):
        c.feed("more")


def test_abbreviation_guard_segment_level():
    # The merge can hide a wrong abbreviation split, so the boundary
    # itself is asserted here: one segment, "Dr." inside it.
    from src.inference.remote_tts import _extract_segments
    assert _extract_segments("I saw Dr. Smith there.") == ["I saw Dr. Smith there."]


@pytest.mark.parametrize("token", ["Dr", "DR", "dr", "Mr", "MR", "Fig", "No"])
def test_abbreviation_guard_case_insensitive(token):
    from src.inference.remote_tts import _extract_segments
    text = f"I saw {token}. Smith there at the clinic downtown ok."
    assert _extract_segments(text) == [text.strip()]


def test_paragraph_break_after_period_splits():
    from src.inference.remote_tts import _extract_segments
    # A sentence-final period glued to a paragraph break must split at
    # the paragraph, not swallow the newlines (live PH5 bug).
    text = 'He dusted the face.\n\nMr. Grumbleswick was speechless.'
    segs = _extract_segments(text)
    assert segs == ['He dusted the face.', 'Mr. Grumbleswick was speechless.']


def test_no_chunk_strands_the_name():
    # The live failure shape: never a bare "Mr." chunk, never a chunk
    # ending in "Mr.", the name stays with its title.
    text = (
        'duster to "dust" his bewildered face.\n\nMr. Grumbleswick was '
        'speechless, utterly defeated by the force of the enthusiasm.'
    )
    chunks = split_text_into_chunks(text)
    assert not any(c.rstrip().endswith("Mr.") or c == "Mr." for c in chunks)
    assert any("Mr. Grumbleswick" in c for c in chunks)
