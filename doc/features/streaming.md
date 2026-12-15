# Streaming chat to speech

Bella streams chat tokens from the inference endpoint, splits them into
sentence chunks as they arrive, and synthesizes each completed sentence
immediately — so Bella starts speaking after roughly the first sentence
instead of after the full response.

Measured live (trace-panel comparison, voice `clara`):
first audio at **0.85 s** from turn commit versus **4.88 s** for the
non-streaming path on the same prompt (5.7x), with 31 of 32 `tts.chunk`
events firing *during* generation. The feature ships behind
`BELLA_STREAM_CHAT` (default on); turning it off restores the original
wait-for-the-full-text loop.

## Pipeline

```
user speech ends
        │
        ▼
stream_chat_response (Bella/src/llm/chat_manager.py)
        │  same prompt construction as the non-streaming path,
        │  but generate_stream() (llama_client.py) requests stream=True
        │  and yields visible deltas through ThinkStripFilter
        ▼
text deltas ──► StreamingSentenceChunker (remote_tts.py)
        │        feed(delta) -> completed sentences
        │        flush()     -> tail sentences at end of stream
        ▼
completed chunk ──► clean_response_for_tts ──► tts_engine.generate_speech(stream=True)
        │                                           │
        │  speak_streaming_response (Bella/main.py)│  sequential synthesis:
        │  owns the loop above; accumulates the    │  the LLM cannot run
        │  raw text, appends history in finally   │  far ahead of TTS
        ▼                                           ▼
   stream.complete                          playback queue -> pacat
```

Key pieces, all additive on top of the non-streaming path:

| Piece | Where | Role |
|-------|-------|------|
| `generate_stream` + `ThinkStripFilter` | `src/llm/llama_client.py` | Streaming twin of `generate`; strips reasoning tokens incrementally so thinking text never reaches TTS; closes stream and client in `finally` |
| `stream_chat_response` | `src/llm/chat_manager.py` | Same prompt construction as `generate_chat_response`, yields clean deltas; errors pass through unconverted |
| `StreamingSentenceChunker` | `src/inference/remote_tts.py` | Incremental sentence splitter, structurally identical to the batch `split_text_into_chunks` (see chunking rules) |
| `speak_streaming_response` | `main.py` | The consumer: feeds the chunker, speaks chunks, records history exactly once in `finally` |
| `stream_chat()` accessor | `src/inference/config.py` | Reads `BELLA_STREAM_CHAT` |

## Configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `BELLA_STREAM_CHAT` | `1` (on) | Stream chat tokens to TTS sentence-by-sentence. Falsy values (`0`, `false`, `off`, `no`) restore the non-streaming loop |

## Trace events

Emitted on the existing tracer timeline (`--panel` renders them):

| Event | Meaning |
|-------|---------|
| `chat.first_token` | Timed from turn commit (state `THINKING`) to the first visible delta. The zero-point is the turn commit — today the silence timer; once an end-of-utterance model decides turn ends (see the [interaction roadmap](../../Bella/docs/interaction_roadmap.md)), that decision. The event records which source committed the turn |
| `chat.chunk` | One chunk handed to TTS (`index`, 80-char preview) — shows generation and synthesis overlapping |
| `stream.complete` | End of turn: `complete=true` on normal end, `false` on mid-stream failure or cancellation |
| `state=SPEAKING` | Emitted lazily on the first chunk handed to TTS — a turn cancelled before first audio never marks SPEAKING |

Reading rule: the existing `tts.chunk` timestamp marks synthesis
**completion**; first audio for a chunk is `event_t − synth_ms + ttft_ms`
(each `tts.chunk` carries its own TTFT).

## Chunking rules

Shared by the batch path (non-streaming fallback) and the incremental
chunker — the same predicates, so streamed and non-streamed rendering of
the same text produce identical chunk lists (a property test enforces
this over every delta size):

- A terminator `.?!` or newline splits only when followed by whitespace
  or end of text. This is what keeps `3.5`, `v1.2.3` and `e.g.`
  intact — the original batch splitter broke on the decimal case
  ("3. 5", spoken as "three... five").
- Known abbreviations (`Dr`, `Mr`, `Mrs`, `Ms`, `Prof`, `Sr`, `Jr`, `St`,
  `vs`, `etc`, `e.g`, `i.e`, `Fig`, `No`, `Inc`, `Ltd`, `Co`, `U.S`)
  never split.
- A trailing terminator run is held until the next delta decides it, so
  `...` chunks the same regardless of how the stream was sliced into
  deltas (delta-size independence).
- Short segments merge up to `MIN_CHUNK_LENGTH = 35` characters; a
  300-character unpunctuated clause is no longer one giant chunk —
  `MAX_CHUNK_LENGTH = 250` caps chunks with a backward scan to the
  safest boundary.

## Design decisions

**Own sentence-buffer pattern, not the RealtimeTTS library.** Research
against pinned upstream commits found RealtimeTTS's watermark
backpressure measured broken (it does nothing), its `stop()` leaves the
LLM producer running, and adopting it would trade away the control Bella
needs over its own playback queue. The ~200-line reimplemention against
`remote_tts` keeps the pipeline debuggable by construction.

**Sequential per-chunk synthesis as implicit backpressure.** Chunks are
handed to TTS one at a time, awaited, so the LLM producer cannot run far
ahead of audio. No watermark bookkeeping needed — the natural shape of
Bella's existing playback queue is the bound.

**Cancellation seams now, barge-in later.** Streaming creates an overlap
between generation and playback that future barge-in (see the
[interaction roadmap](../../Bella/docs/interaction_roadmap.md)) plugs
into. The seams are built but inert:

- The streaming turn runs as a cancellable `asyncio.Task`; the loop owns
  a turn epoch, and stale chunks are discarded at the source (a
  cancelled turn cannot speak after a new one starts).
- Interrupt means *discard, never flush*: on cancellation the chunker's
  pending text is dropped, not spoken. Normal end flushes.
- History (raw accumulated text) is appended exactly once in `finally`
  — normal end, error and cancellation all record the turn;
  `stream.complete=false` marks the incomplete ones.
- `tts_engine.stop()` is a request, not a barrier; callers needing a
  synchronous stop await the turn task (500 ms ceiling — measured worst
  case is far below it; exceeding the ceiling means genuinely stuck and
  is logged).
- The interrupt *caller* arrives with the barge-in feature: bump the turn
  epoch, `tts_engine.stop()`, `await cancel_turn_task(task)`.

**Flag containment.** `BELLA_STREAM_CHAT=0` restores the original loop;
reverting the feature is a config change, not a code change. The batch
chunker number-safety fix applies to both paths deliberately — flag-off
differs from pre-feature behavior only by strictly better chunking.

## Testing

```bash
uv run pytest            # full suite from the repo root (offline)
uv run pytest -m live    # against the real endpoint in Bella/.env
```

Coverage relevant to this feature: batch chunker regression corpus
(decimals, versions, abbreviations, ellipsis runs, run-on clauses),
chunker parity property suite (same chunks for 1-char, ~3-char, ~7-char
and whole-string delta feeds), streaming consumer (flag on/off,
thinking-tag exclusion, mid-stream failure, cancellation — no hang, no
double-speak, pending discarded), and the mock endpoint's chat route in
`Bella/tests/inference/mock_endpoint.py`.

## Known gotchas

- Boundary-rule bugs must be tested at *segment* level, not only on
  whole-text output: the first abbreviation guard was case-broken and
  survived whole-text tests because the 35-char merge masked it.
- `LD_LIBRARY_PATH` leaking from a VS Code session breaks the inference
  servers — prefix app/server runs with `env -u LD_LIBRARY_PATH`.
- llama-swap evicts Bella's whole model quartet when a larger model
  claims the GPU; warmups then queue and look hung. Check
  `llama-swap.log` for eviction lines and `nvidia-smi` before assuming a
  Bella bug.
