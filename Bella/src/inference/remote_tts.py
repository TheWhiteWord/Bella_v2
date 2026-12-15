"""Remote text-to-speech client.

Bella does not run TTS models locally. Speech is synthesized by an external
OpenAI-compatible endpoint (POST /v1/audio/speech), e.g. llama-swap fronting
audio.cpp servers. This wrapper keeps the realtime voice-chat logic that IS
Bella's business — sentence chunking for low first-word latency, a persistent
pacat playback stream, queued sequential playback — and only swaps local model
inference for HTTP requests.

Two transports are supported and selected automatically:
  - Streaming: request "stream_format": "sse" and consume speech.audio.delta
    events (base64 raw int16 mono PCM) as they arrive, writing each chunk to
    the playback stream immediately.
  - Whole-file: any endpoint that answers with audio bytes (standard OpenAI
    behaviour) gets its WAV decoded and queued in one piece.

Voice names are per-request in the body; the voices a model exposes can be
listed via GET /v1/audio/voices.
"""
import asyncio
import base64
import io
import json
import logging
import re
import subprocess
import time
import wave
from typing import List, Optional, Tuple

import httpx

from src.inference import config
from src.utility.tracer import tracer

logger = logging.getLogger("remote_tts")

MIN_CHUNK_LENGTH = 35  # Target characters per TTS request for natural prosody
MAX_CHUNK_LENGTH = 250  # Chunk cap so audio never starves on run-on text

# Abbreviations whose trailing period must not end a sentence, even with
# whitespace after it ("Dr. Smith", "e.g. of this"). Case-insensitive;
# entries with inner dots keep them ("e.g", "i.e", "U.S").
ABBREVIATIONS = (
    "Dr",
    "Mr",
    "Mrs",
    "Ms",
    "Prof",
    "Sr",
    "Jr",
    "St",
    "vs",
    "etc",
    "e.g",
    "i.e",
    "Fig",
    "No",
    "Inc",
    "Ltd",
    "Co",
    "U.S",
)

# A terminator run plus any closing quotes/brackets that belong to it.
_BOUNDARY_RE = re.compile(r"[.!?\n]+[\"')\]]*")
# Word ending right before a terminator ("e.g", "U.S", "Dr", "12").
_TOKEN_BEFORE_RE = re.compile(r"([\w.]+)\s*$")
# Lowercase view of ABBREVIATIONS: the membership test lowercases the
# token, so the comparison must be case-insensitive in both directions.
_ABBREVIATIONS_LOWER = frozenset(a.lower() for a in ABBREVIATIONS)


def _is_sentence_end(text: str, match: re.Match) -> bool:
    """True if a terminator-run match actually ends a sentence there."""
    run = match.group(0)
    end = match.end()
    after = text[end] if end < len(text) else ""
    # A newline anywhere in the run is a deliberate break in the text —
    # including a sentence-final period glued to a paragraph break
    # ("face.\n\n"), which must split, not swallow the newlines.
    if "\n" in run:
        return True
    # A . ! ? run not followed by whitespace or end of text never splits:
    # this is what keeps "3.5", "v1.2.3" and "Hello.World" in one segment.
    if after and not after.isspace():
        return False
    if "." in run:
        token = _TOKEN_BEFORE_RE.search(text[: match.start()])
        if token and token.group(1).lower() in _ABBREVIATIONS_LOWER:
            return False
    return True


def _cut_position(text: str) -> int:
    """Cut point for an over-long chunk, scanning backwards from the cap.

    Priority: a sentence terminator run the boundary rules accept, then
    semicolon/colon, then comma (both requiring whitespace after), then a
    word boundary. Never cuts inside a number, version, URL or delimiter
    run: terminators reuse _is_sentence_end, and colon/comma cuts require
    whitespace after, which excludes "localhost:8000" and "1,000".
    """
    limit = min(MAX_CHUNK_LENGTH, len(text))
    for match in reversed(list(_BOUNDARY_RE.finditer(text))):
        if match.end() > limit or match.end() >= len(text):
            continue
        if _is_sentence_end(text, match):
            return match.end()
    for pattern in (r"[;:]", r","):
        cut = 0
        for match in re.finditer(pattern, text):
            end = match.end()
            if end <= limit and (end == len(text) or text[end].isspace()):
                cut = end
        if cut:
            return cut
    for i in range(limit - 1, 0, -1):
        if text[i].isspace():
            return i
    return 0


def _split_overlong(segment: str) -> List[str]:
    """Split a single over-long segment into pieces within the cap."""
    pieces = []
    rest = segment
    while len(rest) > MAX_CHUNK_LENGTH:
        pos = _cut_position(rest)
        if pos <= 0:
            # One huge token with no safe boundary: a prosody break is
            # better than audio starvation.
            logger.debug(
                "chunker hard split at %d chars (no safe boundary)",
                MAX_CHUNK_LENGTH,
            )
            pos = MAX_CHUNK_LENGTH
        piece = rest[:pos].strip()
        if piece:
            pieces.append(piece)
        rest = rest[pos:].lstrip()
    if rest.strip():
        pieces.append(rest.strip())
    return pieces


def _extract_segments(text: str) -> List[str]:
    """Segments of a COMPLETE text: strips whitespace, drops none."""
    raw_segments = []
    start = 0
    for match in _BOUNDARY_RE.finditer(text):
        if not _is_sentence_end(text, match):
            continue
        segment = text[start : match.end()]
        if segment.strip():
            raw_segments.append(segment.strip())
        start = match.end()
    tail = text[start:]
    if tail.strip():
        raw_segments.append(tail.strip())
    return raw_segments


def _merge_step(buffer: str, segment: str, min_length: int) -> Tuple[List[str], str]:
    """One fold step of the merge+cap pipeline.

    Returns the chunks this step emits and the new merge buffer. Shared
    by the batch function and StreamingSentenceChunker so both paths
    apply identical merge and cap semantics.
    """
    out: List[str] = []
    candidate = buffer + " " + segment if buffer else segment
    if len(candidate) > MAX_CHUNK_LENGTH and buffer:
        # Merging would overshoot the cap: emit what is buffered and
        # retry the segment on its own.
        out.append(buffer)
        buffer = ""
        candidate = segment
    if len(candidate) > MAX_CHUNK_LENGTH:
        pieces = _split_overlong(candidate)
        out.extend(pieces[:-1])
        candidate = pieces[-1]
        if len(candidate) >= min_length:
            out.append(candidate)
            return out, ""
    buffer = candidate
    if len(buffer) >= min_length:
        out.append(buffer)
        buffer = ""
    return out, buffer


def split_text_into_chunks(text: str, min_length: int = MIN_CHUNK_LENGTH) -> List[str]:
    """Split text on sentence boundaries, merging short segments.

    A terminator run (. ? ! or newline, plus any closing quote/bracket that
    joins it) ends a segment only when followed by whitespace or end of
    text, and only when the word before it is not a known abbreviation —
    so "3.5", "v1.2.3", "Hello.World", "Dr. Smith" and "e.g." stay inside
    one segment. Segments are merged until they reach min_length characters
    so the synthesizer gets reasonably sized, naturally paced chunks, and
    capped at max length: an over-long segment is cut at the safest
    boundary before the cap (terminator, semicolon/colon, comma, word),
    and the merge never produces a chunk past the cap.

    Args:
        text: The text to split.
        min_length: Minimum characters per emitted chunk.

    Returns:
        List of text chunks.
    """
    raw_segments = _extract_segments(text)

    chunks = []
    current_buffer = ""
    for segment in raw_segments:
        new_chunks, current_buffer = _merge_step(current_buffer, segment, min_length)
        chunks.extend(new_chunks)
    if current_buffer:
        chunks.append(current_buffer)
    return chunks


class StreamingSentenceChunker:
    """Incremental sibling of split_text_into_chunks.

    Fed text deltas as they arrive (feed), it emits exactly the chunks
    the batch function produces for the concatenated text (parity).
    A chunk is emitted by feed only when no future delta can change it:
    completed segments that crossed the merge threshold or were cap-cut.
    A boundary touching the end of the pending text is HELD until the
    next delta or flush decides it — its acceptance ("...") or even its
    content ("3." + "5") depends on what comes next. flush applies
    end-of-text semantics and returns the remaining chunks.

    Pure logic: no I/O, no config, no logging.
    """

    def __init__(self, min_length: int = MIN_CHUNK_LENGTH) -> None:
        self._min_length = min_length
        self._pending = ""
        self._buffer = ""
        self._flushed = False

    def feed(self, delta: str) -> List[str]:
        """Add a delta, return the chunks it made final."""
        if self._flushed:
            raise RuntimeError("StreamingSentenceChunker already flushed")
        self._pending += delta
        chunks: List[str] = []
        while True:
            consumed = False
            for match in _BOUNDARY_RE.finditer(self._pending):
                if match.end() >= len(self._pending):
                    # Trailing terminator run: hold until the next
                    # delta or flush decides it.
                    return chunks
                if not _is_sentence_end(self._pending, match):
                    continue
                segment = self._pending[: match.end()].strip()
                self._pending = self._pending[match.end() :].lstrip()
                new_chunks, self._buffer = _merge_step(
                    self._buffer, segment, self._min_length
                )
                chunks.extend(new_chunks)
                consumed = True
                break
            if not consumed:
                return chunks

    def flush(self) -> List[str]:
        """End of stream: emit the remaining chunks (may be several)."""
        if self._flushed:
            return []
        self._flushed = True
        chunks: List[str] = []
        for segment in _extract_segments(self._pending):
            new_chunks, self._buffer = _merge_step(
                self._buffer, segment, self._min_length
            )
            chunks.extend(new_chunks)
        if self._buffer:
            chunks.append(self._buffer)
            self._buffer = ""
        self._pending = ""
        return chunks


def wav_to_pcm(wav_bytes: bytes) -> Tuple[int, bytes]:
    """Extract raw PCM frames and sample rate from a WAV byte string.

    Args:
        wav_bytes: RIFF/WAVE file content.

    Returns:
        Tuple of (sample_rate, raw 16-bit PCM bytes).
    """
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    return rate, frames


def _extract_delta_pcm(data: str) -> Optional[bytes]:
    """Extract PCM bytes from one SSE data payload, or None if it is not an
    audio delta.

    Handles both wire formats: JSON events with the audio base64 in an
    "audio" field (audio.cpp), and raw base64 payloads behind "event:" lines.
    """
    if data.startswith("{"):
        try:
            obj = json.loads(data)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None
        event_type = str(obj.get("type", ""))
        if event_type and "audio.delta" not in event_type:
            return None
        audio = obj.get("audio")
        if not isinstance(audio, str):
            return None
        try:
            return base64.b64decode(audio)
        except Exception:
            return None
    try:
        return base64.b64decode(data, validate=True)
    except Exception:
        return None


def _extract_done_ttft(data: str) -> Optional[float]:
    """TTFT in milliseconds from a speech.audio.done JSON event, if present."""
    if not data.startswith("{"):
        return None
    try:
        obj = json.loads(data)
        if isinstance(obj, dict) and "audio.delta" not in str(obj.get("type", "")):
            timing = obj.get("timing")
            if isinstance(timing, dict) and "ttft_ms" in timing:
                return float(timing["ttft_ms"])
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return None


class RemoteTTS:
    """TTS engine that synthesizes speech on a remote endpoint and streams it
    to a PulseAudio/PipeWire sink via a persistent pacat process."""

    def __init__(
        self,
        sink_name: Optional[str] = None,
        model: Optional[str] = None,
        voice: Optional[str] = None,
        sample_rate: Optional[int] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        """Initialize the remote TTS client. No network requests are made here.

        Args:
            sink_name: PulseAudio sink to play audio on. If None, uses the
                default sink.
            model: TTS model id. If None, uses BELLA_TTS_MODEL from config.
            voice: Voice name. If None, uses BELLA_TTS_VOICE from config.
            sample_rate: Sample rate of streamed PCM audio. If None, uses
                BELLA_TTS_SAMPLE_RATE from config.
            transport: Optional httpx transport override (used by tests).
        """
        self.base_url = config.base_url("tts")
        self.model = model or config.tts_model()
        self.voice = voice or config.tts_voice()
        self.stream_sample_rate = sample_rate or config.tts_sample_rate()
        self._transport = transport
        self.sink_name = sink_name
        self.is_stopped = False

        if not self.model:
            raise ValueError(
                "No TTS model configured. Set BELLA_TTS_MODEL in .env to one of "
                "the model ids exposed by the endpoint (GET /v1/models)."
            )
        if not self.voice:
            raise ValueError(
                "No TTS voice configured. Set BELLA_TTS_VOICE in .env to one of "
                "the voices exposed by the TTS model "
                "(GET /v1/audio/voices?model=<id>)."
            )

        if not self.sink_name:
            try:
                result = subprocess.run(
                    ["pactl", "get-default-sink"],
                    capture_output=True, text=True, check=True,
                )
                self.sink_name = result.stdout.strip()
                logger.info(f"Using default audio sink: {self.sink_name}")
            except Exception as e:
                logger.debug(f"Could not get default audio sink: {e}")

        self._playback_queue: asyncio.Queue = asyncio.Queue()
        self._current_process: Optional[asyncio.subprocess.Process] = None
        self._process_rate: Optional[int] = None
        self._playback_worker_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # Startup validation
    # ------------------------------------------------------------------

    async def check(self) -> None:
        """Validate that the configured model and voice exist on the endpoint.

        Raises:
            ConnectionError: If the endpoint is unreachable.
            ValueError: If the configured model or voice is not available.
        """
        models = await config.list_models("tts")
        available = [m.get("id") for m in models if m.get("id")]
        if self.model not in available:
            raise ValueError(
                f"TTS model '{self.model}' is not available on "
                f"{self.base_url}. Available models: {available}"
            )

        voices = await config.list_voices(self.model, "tts")
        if voices and self.voice not in voices:
            raise ValueError(
                f"Voice '{self.voice}' is not available for model "
                f"'{self.model}'. Available voices: {voices}"
            )

    async def list_voices(self) -> List[str]:
        """Voices exposed by the configured TTS model."""
        return await config.list_voices(self.model, "tts")

    # ------------------------------------------------------------------
    # Public engine interface (mirrors the former ChatterboxTTSWrapper)
    # ------------------------------------------------------------------

    async def generate_speech(self, text: str, stream: bool = True) -> None:
        """Generate and play speech from text.

        Args:
            text: Text to convert to speech.
            stream: If True, splits text into sentence chunks and requests
                streamed synthesis per chunk to reduce first-word latency.
        """
        if not text:
            return

        self.is_stopped = False
        self._ensure_worker()

        chunks = split_text_into_chunks(text) if stream else [text]
        for chunk in chunks:
            if self.is_stopped:
                break
            await self._synthesize_chunk(chunk, stream=stream)

    async def wait_until_done(self) -> None:
        """Wait until all queued audio has finished playing."""
        await self._playback_queue.join()
        # Deterministic pause for the OS to flush its pipe buffer to the
        # speakers; same reasoning as the previous local-engine wrapper.
        await asyncio.sleep(1.0)

    def stop(self) -> None:
        """Stop any ongoing generation and audio playback."""
        self.is_stopped = True

        if self._current_process:
            try:
                if self._current_process.stdin:
                    self._current_process.stdin.close()
                self._current_process.terminate()
            except Exception:
                pass

        while not self._playback_queue.empty():
            try:
                self._playback_queue.get_nowait()
                self._playback_queue.task_done()
            except asyncio.QueueEmpty:
                break

    async def shutdown(self) -> None:
        """Properly shut down the TTS engine and clean up resources."""
        self.stop()

        if self._playback_worker_task:
            self._playback_worker_task.cancel()
            try:
                await self._playback_worker_task
            except (asyncio.CancelledError, Exception):
                pass
            self._playback_worker_task = None

        if self._current_process:
            try:
                if self._current_process.returncode is None:
                    self._current_process.kill()
                    await asyncio.wait_for(self._current_process.wait(), timeout=1.0)
            except Exception:
                pass
            self._current_process = None

    # ------------------------------------------------------------------
    # Synthesis
    # ------------------------------------------------------------------

    def _speech_payload(self, text: str, stream: bool) -> dict:
        payload = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
        }
        if stream:
            # audio.cpp: SSE speech.audio.delta events (base64 PCM).
            # Standard OpenAI-compatible endpoints ignore or reject this;
            # the fallback below handles both.
            payload["stream_format"] = "sse"
        else:
            payload["response_format"] = "wav"
        return payload

    async def _synthesize_chunk(self, text: str, stream: bool = True) -> None:
        """Request synthesis of one text chunk and enqueue the audio.

        Streams speech.audio.delta events directly to the playback queue when
        the endpoint supports it; otherwise falls back to the whole-file
        response.
        """
        url = f"{self.base_url}/audio/speech"
        timeout = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
                response = await client.post(url, json=self._speech_payload(text, stream))

                if response.status_code >= 400 and stream:
                    # The streaming hint can fail in two ways: strict OpenAI
                    # servers reject the unknown body field (400), and
                    # audio.cpp refuses streaming against a model configured
                    # without mode=streaming (500). Retry whole-file either way.
                    logger.info("Streaming request failed (HTTP %d); falling back to whole-file synthesis",
                                response.status_code)
                    response = await client.post(url, json=self._speech_payload(text, stream=False))

                response.raise_for_status()

                content_type = response.headers.get("content-type", "")
                stats = {}
                if "text/event-stream" in content_type:
                    stats = await self._consume_sse(response)
                else:
                    rate, pcm = wav_to_pcm(response.content)
                    if self.is_stopped:
                        return
                    await self._playback_queue.put((rate, pcm))
            tracer.timed("tts.chunk", started,
                         text=text[:60], deltas=stats.get("deltas"),
                         ttft_ms=stats.get("ttft_ms"))
        except httpx.HTTPStatusError as e:
            logger.error(
                f"TTS request failed (HTTP {e.response.status_code}): "
                f"{e.response.text[:200]}"
            )
        except Exception as e:
            logger.error(f"Error in speech generation chunk: {e}")

    async def _consume_sse(self, response: httpx.Response) -> dict:
        """Parse an SSE synthesis stream and enqueue PCM deltas as they arrive.

        Two wire formats are handled:
          - JSON data lines (audio.cpp): {"type": "speech.audio.delta",
            "audio": "<base64 PCM>"}, terminated by a speech.audio.done event
            that carries a timing report.
          - Raw base64 data lines behind "event:" name lines (other servers).

        Returns:
            Stats dict with "deltas" (count) and "ttft_ms" (endpoint-reported
            time to first audio, when the stream includes it).
        """
        current_event = None
        deltas = 0
        ttft_ms = None
        async for line in response.aiter_lines():
            if not line.strip():
                current_event = None
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
                continue
            if not line.startswith("data:"):
                continue

            data = line.split(":", 1)[1].strip()
            if not data or data == "[DONE]":
                continue
            if current_event is not None and "audio.delta" not in current_event:
                continue

            pcm = _extract_delta_pcm(data)
            if pcm is None:
                # Non-delta JSON events (e.g. speech.audio.done) carry timing
                ttft_ms = _extract_done_ttft(data) or ttft_ms
                continue

            if self.is_stopped:
                return {"deltas": deltas, "ttft_ms": ttft_ms}
            # Enqueue each delta as it arrives: deltas are already audio-sized
            # (~80 ms), so playback starts with the first event.
            deltas += 1
            await self._playback_queue.put((self.stream_sample_rate, pcm))

        if ttft_ms is not None:
            logger.info("SSE synthesis: %d deltas, TTFT %.0f ms", deltas, ttft_ms)
        return {"deltas": deltas, "ttft_ms": ttft_ms}

    # ------------------------------------------------------------------
    # Playback
    # ------------------------------------------------------------------

    def _ensure_worker(self) -> None:
        if self._playback_worker_task is None:
            self._playback_worker_task = asyncio.create_task(self._playback_worker())

    async def _ensure_pacat(self, rate: int) -> None:
        """Ensure a pacat process is running at the requested sample rate."""
        process = self._current_process
        if process is not None and process.returncode is None and self._process_rate == rate:
            return
        if process is not None:
            await self._close_process(process)
            self._current_process = None

        cmd = ["pacat", "--format=s16le", f"--rate={rate}", "--channels=1"]
        if self.sink_name:
            cmd.extend(["--device", self.sink_name])

        self._current_process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self._process_rate = rate
        logger.debug(f"Started pacat at {rate} Hz on sink '{self.sink_name}'")

    async def _close_process(self, process: asyncio.subprocess.Process) -> None:
        try:
            if process.stdin:
                process.stdin.close()
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
        except Exception:
            pass

    async def _playback_worker(self):
        """Background worker that plays queued PCM sequentially."""
        try:
            while True:
                rate, pcm = await self._playback_queue.get()
                try:
                    if self.is_stopped:
                        continue

                    await self._ensure_pacat(rate)

                    process = self._current_process
                    if process and process.stdin:
                        try:
                            process.stdin.write(pcm)
                            await process.stdin.drain()
                        except (BrokenPipeError, ConnectionResetError):
                            # pacat died; re-init on the next queued piece
                            self._current_process = None
                finally:
                    self._playback_queue.task_done()
        except asyncio.CancelledError:
            if self._current_process:
                await self._close_process(self._current_process)
                self._current_process = None
            while not self._playback_queue.empty():
                try:
                    self._playback_queue.get_nowait()
                    self._playback_queue.task_done()
                except asyncio.QueueEmpty:
                    break
        except Exception as e:
            logger.error(f"Error in playback worker: {e}")
