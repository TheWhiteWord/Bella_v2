# Streaming LLM → TTS cascade: design patterns

Scope: sentence buffering between streamed chat tokens and TTS, cancellation/interrupt
semantics, backpressure, latency metrics, and failure modes for a Python voice assistant
(STT → chat → streaming TTS).

Evidence notes: claims labeled **verified** were obtained by executing the reference code
(the two GitHub repos, Pipecat's aggregator, and Bella's own `split_text_into_chunks`) or are
quoted from the paper/READMEs. Claims labeled **guidance** are design recommendations, not
measurements. Nothing here was sent to a vault or knowledge base.

References examined:

- arXiv 2603.05413v2, *Building Enterprise Realtime Voice Agents from Scratch* (HTML full text, §4.1–4.5, §8, Appendix B).
- `0xkaz/realtime-voice-agent-demo` — README, `backend/app/main.py`, `backend/app/adapters/tts/inworld.py`, `docs/agent-workflow.md`.
- `Yogesh2072/streaming-voice-agent` — `chunking.py`, `pipeline.py`, `audio_buffer.py`, `dsp.py`, `cli.py`, `config.py`, README.
- Pipecat `src/pipecat/processors/aggregators/sentence.py` and `src/pipecat/utils/string.py` (third implementation).
- Bella: `Bella/src/inference/remote_tts.py`, `Bella/tests/inference/test_remote_tts.py`, and `tasks/streaming/spec.md`.

## 1. Sentence-buffer design between streamed chat tokens and TTS

### 1.1 What the buffer has to do

A sentence buffer sits between two producers/consumers with different rates and different
failure modes. It must satisfy four constraints at once:

1. **Never split a unit that must be spoken as one** — a number, abbreviation, version,
   quoted phrase, or a sentence's final punctuation run.
2. **Never wait for the whole reply** — emit as soon as a safe chunk exists, so first audio
   lands after the first sentence rather than after the last token.
3. **Never starve audio** — if the LLM produces a long unpunctuated clause, the buffer must
   have a max-length fallback; otherwise nothing is synthesized until a terminator arrives
   (or the stream ends).
4. **Be incrementally equivalent to the batch path** — for Bella this is an acceptance
   criterion: streamed chunk boundaries must be identical to the existing
   `split_text_into_chunks(full_text)` output, so the same text sounds the same way before
   and after the change.

The buffer is a small state machine: `buffer` (not yet safe to speak), `pending` (complete
segments held back to reach a minimum size), and counters/metrics. The interesting decisions
are where to cut, when to merge, and what to do at the end.

### 1.2 Boundary rules that work

| Rule | Why | If omitted |
|---|---|---|
| Terminator `.`/`!`/`?` followed by whitespace, end-of-string, or a closing quote/bracket | Avoids splitting decimals and mid-token dots (`3.5`, `v1.2.3`) | "It costs 12." / "75 dollars…" — the TTS says the number in two pieces (verified on 0xkaz) |
| Include the closing quote/bracket in the same chunk (`"Stop that."`) | A chunk starting with `"` or `)` is read oddly and looks like a glitch | 0xkaz emits `" Then he left…` as the start of the next chunk (verified) |
| Treat a newline/paragraph break as a boundary | Paragraphs are usually separate thoughts | Long paragraphs are spoken as one run; fewer, longer utterances |
| Merge short segments up to a minimum length (`MIN_CHUNK_LENGTH`, 35–40 chars) | TTS sounds unnatural on fragments ("Sure.", "OK.") and resets prosody per request | Every short sentence becomes its own utterance with a flat, clipped delivery (verified: 3 utterances instead of 1 at min_chars=0) |
| Max-length fallback on chars or estimated duration | Long unpunctuated clauses otherwise block synthesis until a terminator or stream end | Audio starvation; one very long TTS request that may time out or hit input limits (verified: a 300-char no-punctuation clause is emitted only at flush) |
| Clause fallback inside the max (comma, semicolon, colon, dash, conjunction) | Splits at a point a human would also pause | Splitting at an arbitrary character, possibly inside a number or word |
| Treat `…` / `...` as one delimiter run, not three | Ellipses are pauses, not sentence ends | "Wait." / ". ." / " what…" (verified with a naive char-at-a-time incremental chunker) |
| Hold a trailing delimiter run until you know it is complete | Token streams often deliver punctuation one character at a time | The same ellipsis split, depending on delta size (verified: 2 chunks with 1-char deltas, 1 chunk with 7-char or full-string deltas) |
| Join merged segments with exactly one space and strip each segment | The batch splitter reconstructs `text + delimiter`, then joins with a single space; an incremental version that keeps the leading space of the next segment produces double spaces (verified: `"…that?  I am…"`) | Audible/visible double spaces; chunk text differs from the batch path, breaking parity |

Number and abbreviation handling is the hardest part. Two workable strategies:

- **Guard the regex** (what the references do): a period is a sentence end only if it is
  followed by whitespace and the preceding token is not a known abbreviation/number. This
  handles `3.5` and `Dr.` but still needs an abbreviation list (`Dr`, `Mr`, `Mrs`, `Ms`,
  `Prof`, `Sr`, `Jr`, `St`, `vs`, `etc`, `e.g`, `i.e`, `Fig`, `No`, `Inc`, `Ltd`, `U.S`…).
  It also struggles with initials ("J. K. Rowling") and domains/version strings.
- **Normalize before chunking** (more robust): expand abbreviations, spell out or reformat
  numbers/units/dates/versions, and strip markdown/SSML before the chunker sees the text.
  Then the chunker can stay simple. The cost is a normalization step that must be idempotent
  and must not alter meaning (e.g. "12.75 dollars" → "twelve point seven five dollars" vs
  keeping it numeric and letting the TTS read it).

Pipecat takes the first strategy seriously: it uses the `sentencex` tokenizer (multilingual
sentence segmentation with abbreviation/decimal disambiguation), special-cases numbered list
markers (`1. item`) so the marker stays with its item, and rechecks quoted-word endings
(`'She said, "Dr. S'`) so a quote does not create a false split. It requires terminal
punctuation before emitting, and flushes the remainder on `EndFrame`. Its aggregator itself
has no minimum or maximum length logic — it waits for a sentence boundary — so it inherits
the starvation risk if the model emits a long clause without punctuation.

### 1.3 What the reference implementations actually do

All outputs below are real program output from the referenced code (deltas of ~1/7 to 1/9 of
the text, except where noted).

**Yogesh2072 — `SentenceChunker` (`chunking.py`)**

- Regex requires whitespace after the terminator: `[.!?]+["')\]]*\s+|\n+`. This is why
  `3.5` is never split: the period is not followed by whitespace.
- Complete segments go into a `pending` buffer; when `len(pending) >= min_chars` (default
  40, configurable via `VOICE_AGENT_MIN_TTS_CHARS`), the pending text is emitted as one chunk,
  joined with a single space.
- `flush()` returns `pending + buffer` at end of stream, so an unterminated trailing fragment
  is spoken.

Verified behavior (min_chars=40):

| Input | Chunks |
|---|---|
| `The price is 3.5 dollars per unit. That is cheap and fair.` | 1 chunk (decimal intact) |
| `It costs 12.75 dollars total. The next item is 0.5 kg.` | 1 chunk (decimals intact) |
| `Call Dr. Smith. He is a very good doctor and knows the whole city well.` | 1 chunk (the `Dr.` split is absorbed by the merge) |
| `We saw e.g. three examples in the dataset. That made the result clearer.` | 2 chunks, first one contains `e.g.` intact |
| `Hi. How are you? I am fine thanks.` | 1 chunk (all merged) |
| `Wait... what do you mean by that? I am not sure.` | 1 chunk |
| `Hello.World this is a test…` | 1 chunk (no whitespace after the period, so no split) |
| 300-char clause with no punctuation | 1 chunk, emitted only at flush |

With `min_chars=0` the same inputs show the raw boundary rules:

| Input | Chunks (min_chars=0) |
|---|---|
| `Call Dr. Smith. He is…` | `['Call Dr.', 'Smith.', 'He is…']` |
| `We saw e.g. three examples…` | `['We saw e.g.', 'three examples…', 'That made…']` |
| `It costs 12.75 dollars total. The next item is 0.5 kg.` | Decimals remain intact (the whitespace rule still applies); the only splits are at real sentence ends |

min_chars sensitivity on `Hi. How are you? I am fine thanks.`:

- `min_chars=0` → 3 chunks (`Hi.`, `How are you?`, `I am fine thanks.`)
- `min_chars=10` → 2 chunks
- `min_chars=40` → 1 chunk

So the minimum is a direct latency-vs-prosody tradeoff: 0 gives the earliest first audio but
fragments short utterances; 40 gives natural delivery but delays the first chunk until 40
characters have accumulated. The paper's §4.5 uses 10 characters as the minimum — much more
aggressive than 40, and more likely to produce short, flat utterances.

**0xkaz — `_take_sentence` (`backend/app/main.py`)**

- Splits at the first `.`/`!`/`?`/newline, with no whitespace requirement, no minimum length,
  and no maximum length. The remainder starts immediately after the delimiter.
- Sentences are synthesized one at a time and `_speak` is awaited in the LLM loop, so there is
  no sentence queue: the LLM is implicitly blocked while a chunk is synthesized.

Verified behavior:

| Input | Chunks |
|---|---|
| `The price is 3.5 dollars per unit. That is cheap and fair.` | `['The price is 3.', '5 dollars per unit.', 'That is cheap and fair.']` |
| `It costs 12.75 dollars total. The next item is 0.5 kg.` | `['It costs 12.', '75 dollars total.', 'The next item is 0.', '5 kg.']` |
| `Call Dr. Smith. He is…` | `['Call Dr.', 'Smith.', 'He is…']` |
| `We saw e.g. three examples…` | `['We saw e.', 'g.', 'three examples…', 'That made…']` |
| `Hello.World this is a test…` | `['Hello.', 'World this is a test…']` |
| `He said "Stop that." Then he left…` | `['He said "Stop that.', '" Then he left…']` (next chunk starts with a quote) |
| `Hi. How are you? I am fine thanks.` | 3 chunks, one per sentence |
| 300-char clause with no punctuation | 1 chunk, at end |

This is the clearest illustration of why "split on the first terminator" is not enough: the
decimal split is not a subtle prosody issue, it is a content error ("twelve" / "seventy-five"
spoken as separate utterances). The whitespace rule fixes decimals and mid-token dots but not
abbreviations followed by a space; the minimum-length merge absorbs many abbreviation splits
by pulling later text into the same utterance, but only while the merged chunk stays under the
max length.

**Pipecat — `SentenceAggregator` (`src/pipecat/processors/aggregators/sentence.py`)**

- Accumulates `TextFrame`s; when `match_endofsentence(aggregation)` is true, pushes the whole
  aggregation and resets; on `EndFrame`, pushes whatever remains.
- `match_endofsentence` (`utils/string.py`) uses `sentencex`, handles list markers and quoted
  abbreviations, and returns 0 unless a complete sentence with terminal punctuation exists.
- No min/max length in the aggregator: it will wait indefinitely for a boundary.

This is the production-framework position: use a real segmenter rather than a regex, accept
that it waits for punctuation, and put any max-length logic in a separate policy layer.

**Bella — `split_text_into_chunks` (`Bella/src/inference/remote_tts.py:41-77`)**

- `re.split(r"([.!?\n]+)", text)` keeps delimiters with the preceding segment, then merges
  segments with a single space until `len >= MIN_CHUNK_LENGTH` (35), and emits the remainder.
- Because it splits on every `.` run, it is **not number-safe**: verified output

  ```
  "The price is 3.5 dollars per unit. That is cheap and fair."
  → ['The price is 3. 5 dollars per unit.', 'That is cheap and fair.']
  ```

  and

  ```
  "We saw e.g. three examples in the dataset. That made the result clearer."
  → ['We saw e. g. three examples in the dataset.', 'That made the result clearer.']
  ```

  The spaces after the periods come from splitting the decimal/abbreviation and rejoining the
  pieces with a space. The existing tests (`test_remote_tts.py`) cover short sentences, merging,
  two long sentences, no punctuation, and empty input — but not decimals or abbreviations, so
  this behavior is currently unguarded.
- A long no-punctuation clause is one chunk (verified), so the non-streaming path has the same
  starvation property.

**Parity result (important for the spec's acceptance criterion).** I implemented a direct
incremental version of Bella's algorithm — same regex, same 35-char merge, same final flush —
and fed it token-sized deltas. With two fixes it matches the batch output exactly on 9/9 cases:

1. **Hold a trailing delimiter run until it is complete** (otherwise `...` splits when deltas
   arrive one character at a time).
2. **Strip each segment and join with a single space** (otherwise the pending/flush path
   produces double spaces).

Without fix 1, `Wait... what…` produced 2 chunks with 1-char deltas and 1 chunk with 7-char
or whole-string deltas — a parity bug that depends on tokenizer chunking. With both fixes,
all cases (decimals, `e.g.`, `Dr.`, short sentences, ellipsis, newline, quote, long
unpunctuated clause, `Hello.World`) matched the batch output exactly.

That result cuts both ways: parity is achievable, but the reference splitter itself is not
number-safe. If the streamed chunker is made "smarter" while the batch path stays as is, the
acceptance criterion fails; if both are fixed together, parity holds and quality improves.
Recommended sequence: fix `split_text_into_chunks` first (number/abbreviation guards, optional
max-length fallback), add regression tests for decimals/abbreviations/ellipsis, then implement
the incremental class to match the fixed batch function and prove parity with the same harness.

### 1.4 Max-length fallback so audio never starves

Rules I recommend (guidance, with starting points to tune):

- Trigger when the pending buffer reaches **max_chars ≈ 200–300** or an estimated duration
  **max_duration_ms ≈ 10,000–15,000** (estimate at ~15 chars/sec of speech; calibrate to the
  voice).
- Choose the cut point by scanning **backwards** from the limit for the best safe boundary:
  sentence terminator → newline → semicolon/colon → comma → conjunction/dash → word boundary.
  Never cut inside a number, version, URL, email, or a delimiter run.
- If there is no safe boundary before the limit, wait a little longer (up to a hard deadline,
  e.g. 2× the max) because a clause boundary may still arrive; then cut at the last word
  boundary and accept a prosody break. Silently splitting a number is worse than a slightly
  late chunk.
- Apply the same cap to the **merged** pending buffer, not just to raw segments. Otherwise
  `min_chars` merging can produce a 500-character first chunk, which both delays first audio
  and risks TTS input/timeout limits. A good pair is `min 35–40`, `max 200–300`.
- For a single very long token (URL, long word) with no boundary, hard-split at a character
  limit and log it; this is a last resort, not the normal path.
- Count and log fallback splits. A high fallback rate means the model is emitting run-on
  text, the max is too low for the voice, or the input normalization is missing.

In the current Bella splitter there is no max-length path: `split_text_into_chunks` returns
the entire no-punctuation string as one chunk (verified), and the incremental design would
inherit that unless the cap is added to both the batch and incremental functions.

### 1.5 Incomplete trailing text at stream end

Policy for `flush()` / end-of-stream:

- **Normal completion:** flush the remaining `pending + buffer` as one final chunk, even if it
  is short. A short tail is better than silence; do not drop it because it is below the
  minimum. If it is extremely short (a word or two) and the previous chunk is still
  unsynthesized, you may merge it into the previous chunk to avoid a clipped "…and then" —
  but only if that previous chunk has not already been sent; otherwise speak the tail.
- **Stream error/truncation:** speak what arrived, but mark the reply as incomplete in the
  trace/history and consider whether the last fragment is a coherent sentence. The spec's
  edge case says to speak what already arrived and record the full accumulated text; keep
  that, but add a flag (`stream.complete=false`) so the UI/logs do not present a truncated
  answer as complete. If the fragment is clearly a cut-off number or code, consider dropping
  just that fragment rather than reading it aloud — a product decision, but make it explicit.
- **Cancellation/interrupt:** do **not** flush. Discard the buffer and pending text; the user
  interrupted, and speaking a trailing fragment after the cut is wrong. This is the one case
  where "flush at end" must be conditioned on a clean end.
- **Empty stream:** emit nothing and behave like today's empty-response branch; do not send an
  empty TTS request.
- **Sentinel:** the consumer must see a definitive end (normal, error, or cancel) and exit.
  In the reference pipeline, the producer puts `None` after the loop; with `asyncio.TaskGroup`
  an exception in the producer cancels the consumer, which also prevents a hang. If you hand
  roll the queue, use `try/finally` to always put a sentinel, or the consumer blocks forever
  when the producer dies.
- **Idempotency:** `flush()` should clear its state and be safe to call once; a second call
  should return nothing. Avoid flushing twice after a normal end plus an error path.

### 1.6 Recommended shape for the buffer (guidance)

```
feed(delta):
    buffer += delta
    while a complete segment (text + terminator run, terminator run not at EOF) exists:
        segment = take_segment()
        pending = merge(pending, segment)      # single space, strip
        if len(pending) >= MIN: emit(pending); pending = ""
    if len(pending) >= MAX or safe_cut(pending) exists within MAX:
        emit(cut_safe(pending)); pending = remainder

flush(complete: bool):
    if not complete: discard pending/buffer; return
    emit(pending + buffer) if non-empty
```

Key invariants: a segment is emitted only when its terminator run is known complete; the
cut point is a safe boundary; `MAX` caps both raw and merged text; `flush` is conditioned on
a clean end; and the incremental output equals the batch output for the same input.

### 1.7 Latency cost of the rules

- The minimum-length merge delays the first chunk until `MIN` characters accumulate. At
  ~15 chars/sec of *speech*, 35 characters is ~2.3 seconds of audio, but generation usually
  produces 35 characters faster than that (the arxiv measured LLM inter-token latency of
  ~34 ms, ~17.5 tok/s); the delay is generation-bound, not speech-bound. Still, raising the
  minimum from 10 to 40 adds noticeable first-chunk latency for short replies.
- The arxiv measured **sentence detection at 143 ms** inside a 755 ms TTFA — about 19% of
  first-audio latency. Chunker work is not free; keep it O(buffer) and avoid regex scans over
  the entire history on every token.
- A max-length fallback that waits for a clause boundary adds latency only in the rare
  run-on case; a hard deadline bounds it.
- The largest latency cost is usually not the chunker but the TTS TTFB per request. More,
  smaller chunks increase the number of TTS round trips; fewer, larger chunks increase time
  to first audio. The 35–40 character range is a compromise, not a law.

## 2. Cancellation/interrupt semantics

### 2.1 What actually has to stop

An interrupt touches four resources, not one:

1. **The LLM stream** — stop generating more text (and free server/cost resources if the
   request can be cancelled).
2. **The TTS request/stream** — abort the in-flight synthesis HTTP request and close the
   response; do not keep synthesizing text the user will never hear.
3. **The playback buffer/transport** — discard audio already queued but not heard, and stop
   the audio device/player. Audio that has already been consumed by the speaker cannot be
   unplayed; the client must stop immediately.
4. **Conversation state** — append the partial assistant text to history (both repos do this)
   so the user's interruption is coherent; optionally mark it partial.

Stopping only the TTS while the LLM keeps generating wastes tokens and can fill a queue;
stopping only the LLM while audio keeps playing leaves the user hearing the tail. The
reference implementations cancel the whole response task, which is the simplest correct
envelope, provided cleanup is awaited.

### 2.2 Discard vs drain

| Situation | Policy | Rationale |
|---|---|---|
| User barge-in / interrupt | **Discard** queued sentences, abort in-flight TTS, clear playback buffer | The user has spoken over it; draining wastes time and audio they did not ask for |
| Graceful "stop speaking" (button) | Discard queued, finish or abort the current sentence per product choice; usually abort with a short fade | Same reasoning, but a deliberate control may allow the current phrase to end |
| Provider/voice switch mid-reply | Discard the old reply's remaining audio; start the new voice with a clean buffer | Mixed voices in one utterance sound wrong |
| Session teardown / reconnect | Abort in-flight, clear buffers; optionally drain if the teardown is slow and the user is not present | Avoid orphaned tasks and leaked connections; drain only if it is cheap and the audio is still wanted |
| Stream error mid-reply | Keep what has played; discard queued/unstarted text; do not flush a truncated fragment as if complete | The remainder may be nonsense; mark incomplete |
| Normal end | Drain (that is, play everything already queued) | Nothing is interrupted; the reply must finish |

The key distinction is **what the user is asking for**. Barge-in means "stop now"; a queue
drain means "let the current turn finish". Conflating them produces either cut-off answers
on normal completion or lingering audio after an interrupt.

### 2.3 What the two reference repos do

**Yogesh2072 (`cli.py`)**

- `_interrupt()` cancels the active reply task (`self.current.cancel()`), clears the jitter
  buffer (`self.player.buffer.clear()`), and prints `[interrupted]`.
- `_respond()` finally appends `reply.text` (the partial text accumulated so far) to
  `self.messages`, so context is preserved; `CancelledError` passes through the
  `except Exception` block (it is a `BaseException`), so no error is logged, and the
  `speaking` flag is cleared.
- `speak_reply` runs producer and consumer as tasks under `asyncio.TaskGroup`; cancelling the
  outer task cancels both. The sentence queue is discarded with the task — i.e. **discard**, not
  drain. Audio already in the jitter buffer is removed by `buffer.clear()`.
- The jitter buffer has `clear()` (drop all queued audio), `finish()` (mark end-of-reply so a
  short tail plays even below the prebuffer), and `read()` pads with silence when dry and
  counts `dry_outs`.

**0xkaz (`backend/app/main.py`)**

- `cancel_response(reason)` cancels the in-flight `_respond` task, awaits it (swallowing
  `CancelledError`), sends `{"type":"assistant","phase":"interrupted"}` to the client, and
  clears `response_task`. The comment states that text already generated stays in history
  (`_respond`'s `finally` appends the partial reply).
- A new final user transcript also cancels the in-flight response as a server-side barge-in
  safety net, in addition to the client's `interrupt` message. A config change (provider/voice
  switch) cancels too.
- `_respond` streams text deltas, splits sentences with `_take_sentence`, and `_speak` sends
  an audio `start` marker, PCM frames, and an `end` marker. On cancellation the loop stops;
  the client is expected to halt playback.
- Cancellation is not drained: the task is cancelled and awaited, and the sentence queue does
  not exist (synthesis is sequential per sentence), so there is nothing to drain.

**Bella (`Bella/src/inference/remote_tts.py`)**

- `stop()` sets `is_stopped = True`, terminates the current `pacat` process, and drains
  `_playback_queue` (gets and `task_done()`s every item). It does not cancel an in-flight
  HTTP/SSE task; `_consume_sse` checks `is_stopped` per line and returns, and
  `generate_speech` checks it between chunks. The consumer loop in `main.py` is expected to
  check the same flag (per the spec) and stop consuming deltas.
- This is a **cooperative flag + transport kill**, not task cancellation. It works only if
  the producer checks the flag often enough and the HTTP stream is closed when the consumer
  returns. The in-flight request may continue until the current chunk's stream ends; there is
  no await/cleanup barrier, so a caller that assumes `stop()` is synchronous can overlap the
  next turn with the old stream.
- The playback queue is unbounded; `stop()` clears it, but a producer that is not stopped can
  keep filling it.

Practical rule: treat `stop()` as a request, not a barrier. Either await the producer/consumer
tasks (with a timeout) before starting the next turn, or use an epoch/generation counter so
late work from the old turn is discarded at the source.

### 2.4 Ordering, races, and edge cases

- **Await the cancellation.** Cancelling a task and immediately starting the next turn can
  leave the old producer writing into the same queue/player or appending to the same history.
  0xkaz awaits the cancelled task; Yogesh's agent loop awaits `self.current` after cancel.
  If a task ignores cancellation, the interrupt handler can block — use a timeout and force
  cleanup, but log it.
- **Epoch/generation counter.** Give each turn an id; the producer, chunker, TTS calls, and
  playback worker should reject work whose epoch is stale. This protects against late deltas
  or a cancelled-but-not-yet-finished task speaking after the new turn starts.
- **Idempotent interrupts.** Repeated `interrupt`/stop messages should be no-ops. Check
  `task.done()` and `is_stopped` before cancelling/cleansing.
- **Do not interrupt on partial transcripts or speculative VAD.** Only cut on a final user
  turn or confirmed speech. False barge-in from echo/noise is the most common UX failure.
  Mitigations: echo cancellation, mute/duck the mic while the assistant speaks (Bella's
  recorder is paused while speaking per the spec; Yogesh sends silence when not barging in),
  an echo gate, and a speech-duration threshold.
- **Client-side playback is mandatory.** Server-side clearing does not stop audio already in
  the client's jitter buffer or the OS pipe. Yogesh clears its local buffer; 0xkaz relies on
  the client halting playback; the protocol should include an explicit "stop/clear" control,
  and the client must drop queued PCM, not just stop the current stream.
- **Cut cleanly.** Abruptly closing a pipe/HTTP stream can leave a click. A short fade
  (5–50 ms depending on the transport) on interrupt, and fades at chunk boundaries, reduce
  artifacts. Yogesh applies 5 ms fades between audio chunks; a hard cancel still needs a
  fade-out on the current chunk if the transport allows it.
- **Stop during flush/first audio.** If the interrupt arrives before the first sentence is
  synthesized, abort the TTS request and do not send a start marker; if it arrives after
  playback began, clear the buffer and fade. Handle both in the same path.
- **History.** Append the partial text once, in a `finally`, and avoid appending twice on
  cancel + error. Decide whether partial text is raw or cleaned; Bella currently stores raw.
  A partial answer that ends mid-sentence is acceptable for context but should be marked if
  the UI displays it.

### 2.5 When chat tokens keep arriving

If the LLM stream cannot be cancelled (or cancellation is slow), the alternative is to stop
consuming and discard deltas, but that has costs: the remote generation continues (cost,
latency, quota), and a bounded buffer is still needed so the discarded text does not accumulate.
Preferred order:

1. Cancel the LLM request server-side if the provider supports it (most streaming HTTP/2
   streams do when the client disconnects; not all do).
2. If not, stop reading the stream and close the connection; the server should terminate the
   generation on disconnect. If it does not, set a hard timeout and accept wasted work.
3. Never let the producer run to completion while the consumer is dead unless the reply is
   short and bounded; cap the queue and drop with a metric (`discarded_sentences`).

The 0xkaz design cancels the task, which cancels the LLM iterator and the TTS request together.
Yogesh's TaskGroup does the same. Bella's flag-based stop relies on the consumer loop and the
SSE consumer to notice; the LLM generator in `main.py` must be instructed to stop (the spec
says the consumer must check `is_stopped`), and the underlying llama.cpp/HTTP stream should be
closed rather than merely ignored.

### 2.6 Failure modes in this area

- Orphaned producer task still running after the reply is cancelled, writing to a closed queue
  or appending to history after the new turn started.
- Audio already sent to the client continues playing after the server "stopped" (no client
  clear).
- TTS request not aborted, wasting quota and delaying the next turn's first audio (the next
  turn waits for the old stream to close if a connection/worker is shared).
- Double-speak: the old turn's flush or a late sentence is spoken after the new turn starts.
- Partial history appended twice, or the partial text missing entirely (the user hears the
  interruption but the assistant's partial answer is not in context).
- Stop called before the first audio, then a buffered chunk still plays because the buffer
  clear raced with a write.
- Cancellation swallowing real errors: a broad `except Exception` around the response can
  turn a TTS failure into a silent gap; cancellation (`CancelledError`) must not be swallowed
  as a normal error, and cleanup errors should be logged separately.

## 3. Backpressure between the LLM token producer and the TTS/audio consumer

### 3.1 Three rates, two different bottlenecks

There are three rates in the chain:

- **LLM generation** — tokens/second or characters/second (the arxiv measured ~17.5 tok/s,
  ~34 ms inter-token, on a local vLLM; cloud TTFT varies widely).
- **TTS synthesis** — text characters per second it can produce, usually expressed as RTF
  (real-time factor = synthesis time / audio duration). Lower is faster. The arxiv reports
  ElevenLabs at 0.05–0.10× (10–20× faster than realtime), Qwen2.5-Omni's Talker at ~0.5×
  realtime (~2 s to generate 1 s of audio, RTF ~1.93–1.94), and Qwen3-Omni on the Transformers
  backend at 2.91× RTF (4.6 tok/s) — unusable for realtime.
- **Playback** — fixed at realtime by the sound card/client (48 kHz/24 kHz PCM at 2 bytes per
  sample).

The behavior depends on which pair is bottlenecked:

| Condition | What happens | What to do |
|---|---|---|
| TTS faster than LLM, LLM faster than realtime | Queue stays near zero; TTFA is LLM-first-sentence + TTS TTFB | None; monitor for regressions |
| TTS slower than LLM but faster than realtime (RTF < 1) | Backlog grows while the LLM generates, then drains after the LLM finishes; audio never starves, but the tail's latency grows and memory can grow | Bound the backlog; apply backpressure to the LLM if the tail latency matters; log queue depth |
| TTS slower than realtime (RTF > 1) | The playback buffer drains; underruns/gaps, or a growing audio queue if synthesis outpaces playback? (No — playback is the fixed rate, so the buffer empties) | No queue design fixes this. Use a faster TTS/voice, shorter replies, pre-generation/caching, or accept gaps; measure RTF and dry-outs |
| Playback slower than synthesis (slow client/WS) | Audio queue grows; if unbounded, memory grows; if bounded, the producer must block | Flow-control the transport; bound the audio queue; backpressure to TTS/LLM |

The distinction between "synthesis slower than generation" and "synthesis slower than
realtime" is essential. The first is a scheduling/backlog problem with a eventual drain; the
second is a capacity problem with no drain, and it shows up as underruns, not queue growth.
The arxiv's Qwen2.5-Omni numbers (~0.5× realtime) are the cautionary case: sentence-level
streaming did not save it, because the Talker could not keep up with playback.

### 3.2 What the reference implementations do

**Yogesh2072 — producer/consumer tasks + unbounded queue + jitter buffer**

- `pipeline.py` creates `sentences: asyncio.Queue()` (unbounded), a producer task that feeds
  LLM deltas through `SentenceChunker` and `put`s each sentence, and a consumer task that
  gets sentences, synthesizes with `stream_speech`, and calls `on_audio` for each PCM chunk.
  Both run under `asyncio.TaskGroup`.
- The queue is **unbounded** and the producer does `await sentences.put(sentence)`; with an
  unbounded queue that put never blocks, so the LLM can run to completion while the TTS lags.
  The 250 ms `JitterBuffer` on the audio side is a separate, time-based buffer that absorbs
  network/device jitter; it pads with silence when dry, counts `dry_outs`, and `clear()`s on
  interrupt.
- Concurrency: the LLM producer runs ahead of the TTS consumer; the consumer synthesizes one
  sentence at a time. Consecutive TTS requests are not overlapped in this design (the consumer
  awaits the current sentence's audio stream before taking the next), but the LLM generation
  overlaps with TTS synthesis/playback via the queue.

**0xkaz — sequential per-sentence await (implicit backpressure, no queue)**

- The LLM loop calls `_speak(websocket, tts, sentence)` and awaits it before reading the next
  delta. `_speak` awaits the TTS stream and sends PCM frames as they arrive.
- This is deliberate backpressure: the LLM cannot run ahead, memory is bounded by one
  sentence, and a slow TTS slows generation. The cost is that the LLM is blocked during each
  TTS synthesis/TTFB, and there is no overlap between synthesizing sentence N+1 and playing
  sentence N beyond the audio streaming itself. Between sentences there is a TTS TTFB stall
  (the arxiv measures ~220 ms TTFB for a cloud TTS; 0xkaz's own harness measured Piper
  ~130 ms vs Inworld ~1.7 s first audio on one local run).
- No explicit queue means no unbounded-memory failure mode, but also no ability to keep the
  LLM generating while a slow TTS catches up.

**Bella — sequential chunks + unbounded audio queue + pacat**

- `generate_speech` splits the whole text and loops `await self._synthesize_chunk(chunk)` for
  each chunk: sequential, one TTS request at a time, with the LLM (in the new design) feeding
  chunks incrementally. `_synthesize_chunk` streams SSE deltas into `_playback_queue`
  (unbounded) and the `_playback_worker` writes them to a persistent `pacat` process.
- Backpressure is implicit in the loop: the producer cannot advance past a chunk until that
  chunk's synthesis call returns (and, for SSE, until the stream ends). The audio queue is
  unbounded, so if synthesis is faster than playback it buffers audio in memory; if playback
  is slower than the pipe can take, `stdin.drain()`/pacat backpressure propagates through the
  worker, but the queue itself is not bounded.
- `_synthesize_chunk` catches all exceptions and logs; a failed chunk is skipped and the loop
  continues, leaving an audio gap with no retry or gap marker. The SSE-to-whole-file fallback
  re-requests the same chunk when streaming is rejected (400/500), adding latency and cost.

**Synthetic probe (guidance-supporting, not production):** a 258-character reply with an LLM
at 100 chars/s and a blocking fake TTS at 40 chars/s produced 4 sentences, a peak sentence-queue
depth of 2, the last sentence enqueued at ~2.6 s, and a total of ~7.2 s (TTS-bound). With an
unbounded queue the depth grows with the LLM/TTS ratio; in this short reply it stayed small.
The probe's purpose was to confirm the mechanism (producer runs ahead, consumer is the bottleneck),
not to predict production latency.

### 3.3 Unbounded vs bounded: what to actually do

- **Unbounded queue** (Yogesh, Bella's audio queue) is simple and keeps the producer running,
  but it converts a slow downstream into memory growth and hidden tail latency. With long
  replies and a slow TTS, the LLM can finish the whole reply before the first audio is done;
  on interrupt, a large queue must be discarded (and may be large). It is acceptable when the
  downstream is reliably faster than the producer and replies are short.
- **Bounded queue with `await put`** applies real flow control: the producer blocks when the
  consumer is busy, bounding memory and tail latency. The cost is that LLM generation stalls
  (losing the "generate ahead" benefit) and, if the LLM is remote, you hold a connection/idle
  time. For a voice assistant, bounding by a small number of sentences (e.g. 2–4) or by bytes
  is usually the right default.
- **Drop policies are usually wrong for speech.** Dropping the oldest sentence skips words the
  user heard partially; dropping the newest loses the ending; either way the transcript no
  longer matches the audio. If you must drop under extreme overload, drop whole sentences at a
  boundary, log a metric, and ideally synthesize a short apology — do not drop arbitrary
  chunks inside a sentence.
- **Two-level buffering.** Keep a sentence queue (text, bounded by count/bytes) and an audio
  queue (time-based, e.g. 200–500 ms, not an unbounded byte count). The audio buffer absorbs
  network/device jitter; the sentence queue bounds how far ahead the LLM runs. Confusing the
  two (a huge audio queue) hides underruns until they become glitches.
- **In-flight TTS concurrency.** One request at a time gives consistent voice/prosody and
  avoids rate limits, but serializes TTFB. Overlapping synthesis of sentences N and N+1 can
  improve throughput if the TTS handles concurrency and the voice is stable, at the risk of
  inconsistent prosody, higher latency for the first sentence, and rate-limit/429 storms.
  Start with concurrency 1; only add overlap with measurements and per-voice validation.
- **Flow control at the transport.** If the WebSocket/pipe/sound device is slow, the send
  path must block or buffer boundedly. Python asyncio transports have buffer limits but
  application-level unbounded queues can still grow. Yogesh's jitter buffer deliberately
  keeps the audio callback off the event loop and uses a lock/deque, so a slow device does
  not stall synthesis; Bella's `pacat` worker uses `stdin.drain()` and re-initializes on
  BrokenPipe, which is the right shape, but its input queue is unbounded.

### 3.4 What to do when synthesis is slower than generation

1. **Measure the bottleneck first**: LLM chars/s, TTS chars/s or RTF, queue depth over time,
   audio underruns. TTFA alone hides a growing backlog.
2. **If RTF < 1 but the queue grows**: cap the queue (2–4 sentences) and let the LLM block.
   Accept lower generation throughput for lower tail latency and bounded memory. If the LLM
   must keep generating (e.g. tool calls, long chain), decouple: generate text into a
   bounded buffer and drop/summarize only as a last resort.
3. **If RTF > 1**: the pipeline cannot keep realtime. Options, in order of preference:
   shorter/simpler replies (prompt for concise spoken answers), a faster TTS voice/model,
   pre-animating/caching common phrases, or a different deployment (GPU local TTS vs API).
   Do not "fix" it with a bigger audio buffer; that only moves the gap later.
4. **If the consumer is slow but the TTS is fast** (slow client/network): bound the audio
   queue, apply backpressure to the TTS/LLM, and consider dropping audio for the current
   sentence only on explicit interrupt — not silently.
5. **On overload, degrade gracefully**: shorter first chunk, fewer concurrent requests, skip
   non-essential text (lists, markdown), and surface a metric. A voice assistant that speaks
   200 words when the user asked a quick question is worse than one that speaks the first
   sentence and asks to continue.

Bella-specific: the current sequential per-chunk loop is implicitly backpressured, so the
main risks are (a) unbounded audio queue memory when synthesis outpaces playback, and
(b) a slow TTS making the LLM stream backpressure through the loop, delaying text/history and
the UI. If the new streaming consumer adds a sentence queue, bound it; if it keeps the
current sequential loop, document that the LLM is blocked during each chunk and that the
audio queue is unbounded (cap it or make the worker apply backpressure).

## 4. Metrics to log for latency debugging

### 4.1 Define the clock and the zero first

- Use a monotonic clock (`time.perf_counter`) for durations; never wall-clock for intervals.
- Define the zero per turn explicitly: end of user speech / final transcript (not the first
  token of the LLM, not the start of the HTTP request). The arxiv's TTFA is effectively
  STT + LLM TTFT + TTS TTFB from the turn.
- Use a turn/session id so events can be correlated across processes (LLM, TTS, playback,
  client). Log timestamps per event, not just totals, so you can recompute sums and overlaps.
- Separate server-side and client-observed latency: the client's first audio byte is the only
  true TTFA; server-side first audio byte excludes network/playback.
- Tag cold vs warm (first request after idle/model load) and provider/model/voice. The arxiv's
  means are inflated by cold starts: LLM TTFT P50 337 ms but mean 1141 ms and max 4327 ms on
  vLLM (cold start), while ElevenLabs TTS TTFB is tight at 216–253 ms.

### 4.2 Metric set and starting baselines

| Stage | Metric | Definition | Why / starting reference |
|---|---|---|---|
| STT | final transcript latency | end-of-speech → final transcript (is_final) | arxiv P50 337–509 ms, min 184, max 601 |
| STT | partial → final delta | how much the transcript changes after final | detects unstable streaming/STT misdetection |
| Turn | turn-end detection | VAD/speech-final → final transcript | determines the zero point; 600–700 ms silence thresholds appear in the references |
| LLM | TTFT | first content delta after request | arxiv P50 337 ms (vLLM), 457 ms (cloud); mean/max inflated by cold start |
| LLM | inter-token latency / tokens/s | delta timing and throughput | arxiv 17.5 tok/s, 34 ms average inter-token |
| LLM | first sentence complete | first delta → first chunk emitted by the chunker | arxiv "sentence detection" 143 ms |
| Chunker | chunk latency / queue depth | time a sentence spends buffered; max depth; max chars; fallback count | exposes min/max tuning and starvation |
| TTS | TTFB per chunk | first audio byte after chunk request | arxiv ElevenLabs 219–236 ms P50; 0xkaz harness ~130 ms Piper vs ~1.7 s Inworld on one local run |
| TTS | synthesis time / RTF | synth duration / audio duration | arxiv ElevenLabs RTF 0.05–0.10; Qwen2.5-Omni ~1.93×; Qwen3 Transformers 2.91× |
| TTS | audio bytes/s and chunk count | throughput and fragmentation | detects many small chunks/overhead |
| Pipeline | TTFA | turn zero → first audio byte played (client) | arxiv measured 755 ms (best 729); sequential estimate 958–1054 |
| Pipeline | time to first sentence audio | turn zero → first chunk's audio starts | isolates first-sentence latency from later overlap |
| Pipeline | overlap savings | sequential sum (STT+LLM TTFT+TTS TTFB) − measured TTFA | arxiv: 958/1054 estimated vs 755 measured, i.e. ~200–300 ms from overlap |
| Playback | underruns / dry-outs / glitches | buffer empty, device late, gaps | Yogesh counts `dry_outs`; Bella's pacat can break; these are the real quality signals |
| Playback | queue depth over time | audio bytes/sentences waiting | distinguishes backlog from underrun |
| Conversation | interrupts/cancels | count, reason, time from interrupt to silence | measures barge-in responsiveness and wasted work |
| Conversation | discarded/queued text | sentences discarded, chars dropped | catches backpressure/drop-policy bugs |
| Errors | TTS failures/retries/fallbacks | count, latency, chunk skipped | Bella logs and continues; a silent gap needs a metric |

### 4.3 Instrumentation pattern

- Emit structured events at boundaries: `turn.start`, `stt.final`, `llm.first_token`,
  `llm.delta` (sampled or aggregated, not every token in the trace panel), `chunk.ready`,
  `tts.request`, `tts.first_audio`, `tts.chunk.done`, `audio.played`, `audio.underrun`,
  `turn.end`, `turn.interrupted`. Bella already has `chat.first_token`, `chat.chunk`, and
  `tts.chunk` (with `ttft_ms`) in the tracer; add `tts.first_audio_ms`, `audio.underrun`,
  `queue.depth`, `chunk.max_chars`, and `stream.complete/error` to the same timeline.
- Log per chunk: text (truncated), chars, tokenizer/delta count, request start/end, TTFB,
  synth time, audio bytes, RTF, fallback reason, and the chunk index. This is what makes a
  bad first audio attributable to the LLM, the chunker, the TTS TTFB, or the network.
- Keep per-token logging out of the user-facing trace (too noisy); aggregate to
  counts/percentiles and keep raw deltas in a debug log behind a flag.
- Report distributions (P50/P95/max), not just means, and always with sample size and cold/warm
  split. The arxiv's own table shows why: LLM TTFT P50 337 ms, mean 1141 ms, max 4327 ms;
  STT P50 402, mean 407, max 601; ElevenLabs TTFB 221/226 mean with 216–253 range.
- Record the sequential-sum estimate alongside the measured TTFA. If measured ≈ sum, there is
  no overlap; if measured < sum, the difference is pipelining. That single comparison tells
  whether the architecture is overlapping as designed.
- Log queue depth at a fixed rate (e.g. every 100 ms) plus min/max/peak per turn, not just
  the final value. A peak of 2 in a short reply and a peak of 50 in a long one are different
  problems.
- For cancellation, log: interrupt time, task cancel time, time to actual stop (audio silence),
  discarded sentences/chars, and whether the TTS request was aborted or completed. The gap
  between interrupt and silence is the perceptible latency; the discarded work is the cost.

### 4.4 Attribution example (from the arxiv)

The paper's pipeline test reports LLM TTFT 296 ms, sentence detection 143 ms, TTS synthesis
316 ms, measured TTFA 755 ms — they sum exactly (296 + 143 + 316 = 755). That decomposition is
a useful template: it shows the chunker at 143 ms (~19% of TTFA) and TTS synthesis at 316 ms,
with the LLM TTFT at 296 ms. Their broader estimate uses STT 402/337 + LLM TTFT 457/337 +
TTS TTFB 221/219 = 958/947 ms, and the measured end-to-end 755 ms is below that because the
stages overlap. When building Bella, log the three sums separately:

- sequential bound: STT final + LLM TTFT + TTS TTFB (worst case, no overlap)
- actual: turn zero → first audio byte
- chunk path: LLM TTFT + sentence detection + TTS TTFB for the first chunk (the 755-style sum)

If actual is close to the first-chunk sum, the pipeline is working as designed; if actual is
much larger, look at playback/network or a TTS retry/fallback.

### 4.5 Measurement pitfalls

- **Mean vs P50/P95.** Cold starts and retries create long tails; the mean hides them. Report
  percentiles and the cold/warm split.
- **Wrong zero.** Measuring from the first LLM token instead of end-of-speech makes TTFA look
  better when the LLM is slow to start; measuring from the HTTP request includes connect time
  that may not be the user's wait.
- **Server-only measurement.** First audio byte on the server excludes network jitter, client
  buffering, and the playback start. The client should report its own first-audio time and
  any dry-outs.
- **Small N / one lucky run.** The 0xkaz "~130 ms Piper vs ~1.7 s Inworld" is one local run;
  treat it as a directional signal, not a benchmark. Use a fixed script, multiple runs, and
  the same hardware/network.
- **Mixing chunk sizes.** TTFA depends on the first chunk length and the TTS TTFB; comparing
  runs with different min/max settings is not apples-to-apples. Log the first chunk's chars
  and the TTS model/voice.
- **Counting a retry as success.** A TTS fallback from SSE to whole-file adds a full request;
  the metric should show the fallback path and its latency, not just the final audio.
- **Ignoring the tail.** TTFA can be excellent while later sentences starve or the queue grows.
  Pair TTFA with queue depth, RTF, and underruns over the whole reply.

### 4.6 Minimal log shape (guidance)

```
turn_id, phase, event, t_mono, t_rel_ms, meta
turn.start            t_rel=0
stt.final             t_rel=412  text="..."
llm.first_token       t_rel=760  model=...
llm.first_sentence    t_rel=940  chars=42
chunk.ready index=0   t_rel=941  chars=42  pending_chars=0
tts.request index=0   t_rel=942
tts.first_audio       t_rel=1180 bytes=4800
tts.chunk.done        t_rel=1620 audio_s=1.4 rtf=0.12
audio.played          t_rel=1180.. 
audio.underrun        t_rel=... 
turn.interrupted      t_rel=... discarded_sentences=2
```

The exact field names matter less than having: a monotonic timestamp, a turn id, the stage,
the chunk index, the chunk size, and the derived RTF/TTFA. Bella's tracer already renders a
timeline, so these events can be added without a separate metrics stack.

## 5. Common failure modes and pitfalls

### 5.1 Chunking / text artifacts (verified where noted)

- [ ] **Decimals and thousands separators split**: `3.5` → `3.` / `5`, `12.75` → `12.` / `75`,
      `1,000` may split at the comma if commas are treated as clause boundaries. Verified on
      0xkaz and on Bella's splitter (`'The price is 3. 5 dollars per unit.'`).
- [ ] **Abbreviations split**: `Dr.`, `Mr.`, `e.g.`, `i.e.`, `etc.`, `vs.`, `St.`, `Fig.`,
      `No.`, `U.S.`, initials. Verified at min_chars=0 on 0xkaz and Bella; often masked by
      merging at min 35–40, but not when the following text is short or the chunk boundary
      falls there.
- [ ] **Versions / domains / file names**: `v1.2.3`, `example.com`, `localhost:8000`,
      `bella/src/inference/remote_tts.py`. Splitting these is a content error, not a prosody
      issue.
- [ ] **Ellipsis split by delta size**: `...` becomes `.`/`.`/`.` if the chunker emits on the
      first terminator without holding the delimiter run. Verified with 1-char vs 7-char deltas.
- [ ] **Quotes/brackets**: chunk starts with `"`, `)`, `]` or ends with an opening quote;
      0xkaz leaves `" Then he left…`. Include closers in the same chunk.
- [ ] **No whitespace after a period**: `Hello.World` splits on 0xkaz (no whitespace rule);
      Yogesh's whitespace rule avoids the split but can merge two sentences that should be
      separate (acceptable, but log it).
- [ ] **Markdown / non-speech tokens**: `**bold**`, `_italic_`, backticks, bullet `-`,
      `#`, `>`, emojis, SSML tags (`<break/>`, `<prosody>`) passed literally to TTS. Bella
      has a stateless cleaner (asterisks/markdown/backticks) but it must be applied per chunk
      or buffered across boundaries; a cleaner that spans a chunk boundary can leave a stray
      `*` or split an inline code span.
- [ ] **Thinking/reasoning tokens**: for reasoning models, anything inside a thinking block
      must never reach the chunker or TTS. Incremental stripping is required: a chunk boundary
      inside `…` would speak reasoning. Bella's spec calls this out; the chunker must sit
      downstream of an incremental think-strip, not upstream.
- [ ] **Languages/scripts without spaces**: Chinese/Japanese/Thai have no spaces between
      words; a whitespace-based terminator rule or a word-boundary max-length cut can fail.
      Use a segmenter with language rules (Pipecat/sentencex) or a script-aware splitter.
- [ ] **Numbers read wrong**: chunking is not the same as normalization; `12.75`, `3%`,
      `1,000`, `2026`, `½`, `kg`/`km/h` may be read inconsistently. Decide whether to normalize
      or let the TTS read it, and test the actual voice.
- [ ] **Very long chunks**: no max length → one huge TTS request, possible timeout/input limit,
      and no audio until the end. Verified for Bella/Yogesh/0xkaz on a 300-char no-punctuation
      clause.

### 5.2 Prosody and voice

- [ ] **Short sentences**: "Sure.", "OK.", "Yes." sound clipped/flat when synthesized alone.
      Merge up to a minimum (35–40 chars) — verified 3 vs 1 utterances at min 0 vs 40.
- [ ] **Per-request prosody reset**: every TTS request restarts voice/emphasis; many small
      chunks make the delivery sound staccato even if each chunk is well formed. Fewer, larger
      chunks (within the max) sound more natural; the latency/quality tradeoff is real.
- [ ] **Over-merging**: a 500-character chunk delays first audio and may exceed TTS limits.
      Cap merged text, not just raw segments.
- [ ] **Cut at a comma/clause**: a comma is a pause, not a sentence boundary; using it as a
      primary boundary can chop intonation. Use clause fallback only under the max-length
      trigger.
- [ ] **Voice/instructions per request**: if the voice or style changes between chunks, the
      reply sounds like multiple speakers. Keep voice/instructions stable within a turn; treat
      a provider/voice switch as an interrupt (discard the old audio).
- [ ] **Punctuation removal**: stripping periods/commas for "cleaner" TTS text removes prosody
      cues. Normalize carefully; do not strip terminal punctuation.

### 5.3 Stream/transport/playback

- [ ] **Empty deltas / empty choices**: guard `if not delta or not chunk.choices: continue`
      (the arxiv Appendix B explicitly flags empty SSE chunks). An unguarded delta can append
      whitespace or crash the chunker.
- [ ] **Missing end sentinel**: if the producer dies without putting a sentinel, the consumer
      blocks forever. Use TaskGroup or `try/finally` with a sentinel; distinguish normal end,
      error, and cancel.
- [ ] **Cancellation leaks**: aborting an HTTP stream without closing the response/client can
      leak connections; cancelling a task without awaiting it can leave a producer writing to a
      closed queue. Use context managers/`aclose`, await cancellation (with a timeout), and
      log cleanup failures.
- [ ] **Sample rate/format mismatch**: input 16 kHz vs output 24 kHz (arxiv, Yogesh) or 16 kHz
      (0xkaz/Inworld) requires resampling; naive resampling or mixing rates produces pitch/
      speed artifacts. Bella's TTS sample rate comes from config and pacat is started per rate;
      ensure the queue items carry the rate and the worker does not mix rates in one pacat
      stream (it re-inits on a rate change, which can click).
- [ ] **Chunk size and fades**: very large audio chunks delay playback start; very small chunks
      increase overhead/click risk. 5–20 ms fades at boundaries and a prebuffer (250 ms in
      Yogesh) reduce clicks/underruns. A hard cancel still needs a fade-out if possible.
- [ ] **Underruns/dry-outs**: a jitter buffer that pads with silence avoids choppy gaps but
      produces a pause; count it (`dry_outs`) and tune the prebuffer. Too small → gaps; too
      large → TTFA/responsiveness cost.
- [ ] **Pacat/pipe issues**: BrokenPipe when the audio device dies; re-init can click or drop
      audio. Bella's worker re-inits but does not mark a gap; log it.
- [ ] **SSE format fallback**: if streaming is rejected (400/500), falling back to whole-file
      per chunk adds a full request and latency; the arxiv/0xkaz note that streaming support
      varies by endpoint. Detect and log the fallback; consider a capability check once, not
      per chunk.
- [ ] **Retry storms**: retrying a failed chunk immediately can multiply load and delay the
      reply. Use backoff/limits, and decide whether to skip the chunk (gap) or re-synthesize
      from the last safe boundary.

### 5.4 Conversation/cancellation

- [ ] **Self-hearing / false barge-in**: the assistant hears its own audio or noise and cuts
      itself off. Use headphones or mute the mic while speaking (Yogesh sends silence when not
      barging in), echo cancellation, an echo gate (arxiv), and a speech-duration threshold.
- [ ] **Stopping only one side**: TTS stopped but LLM keeps generating (wasted tokens, queue
      growth), or LLM stopped but audio keeps playing (tail heard). Cancel/stop all four
      resources in 2.1 and await cleanup.
- [ ] **Late audio after interrupt**: client buffer not cleared, or a producer not epoch-checked,
      speaks after the new turn starts. Clear playback client-side and/or server-side; use an
      epoch/generation id.
- [ ] **Partial history**: append the partial assistant text once, in a `finally`, and decide
      raw vs cleaned. Missing partial text loses context; duplicate appends corrupt it.
- [ ] **Stop before first audio / during flush**: handle both; do not send an audio start
      marker for a request that was cancelled, and do not flush a trailing fragment on cancel.
- [ ] **Interrupt during a tool call / multi-step loop**: the LLM may be executing a tool, not
      generating tokens. Cancel the whole agent loop, not just the text stream; otherwise the
      tool result is appended and the next generation starts after the interrupt.
- [ ] **New turn racing the old reply**: ensure the old task is fully dead (or epoch-stale)
      before starting the new one; 0xkaz awaits the cancelled task, Yogesh's loop awaits it.

### 5.5 Backpressure/operations

- [ ] **Unbounded queues**: memory growth with long replies/slow TTS; hidden tail latency;
      large discard sets on interrupt. Bound them and apply flow control (3.3).
- [ ] **TTFA-only optimization**: great first audio, starving tail or growing queue. Pair with
      queue depth, RTF, and underruns.
- [ ] **Cold starts**: model load/first request can dominate (vLLM max 4327 ms in the arxiv).
      Warm the path, log cold/warm separately, and do not tune on a cold run.
- [ ] **Rate limits/429**: many small chunks multiply requests; concurrency and retries can
      trigger them. Use concurrency 1 initially, backoff, and a request budget.
- [ ] **Cost per chunk**: more chunks = more TTS requests/bytes; per-chunk overhead and pricing
      matter. The 35–40 char minimum is a quality/latency choice, not just a technical one.
- [ ] **TTS outage mid-reply**: a failed chunk currently logs and continues (Bella), leaving a
      gap. Decide retry vs skip vs apology, and surface a metric; do not silently continue as
      if nothing happened.
- [ ] **Backlog during long replies**: with an unbounded queue, a long answer can be fully
      generated before playback starts (first audio late, tail fine) or the queue can grow
      unboundedly. Bound the queue and/or cap how far ahead the LLM runs.

### 5.6 Measurement pitfalls

- [ ] Reporting means without percentiles/cold-warm split (arxiv LLM TTFT mean 1141 vs P50 337).
- [ ] Measuring TTFA from the wrong zero (first token vs end of speech vs HTTP request).
- [ ] Server-side only (misses network/client buffering/dry-outs).
- [ ] Comparing different chunk sizes/voices/models as if apples-to-apples.
- [ ] Counting retries/fallbacks as successful first audio.
- [ ] Ignoring tail behavior (queue growth, underruns) because TTFA is good.
- [ ] Treating a single local run (0xkaz's Piper vs Inworld numbers) as a benchmark.

## Sources (URLs)

- arXiv 2603.05413 (abstract and v2 HTML): https://arxiv.org/abs/2603.05413 — https://arxiv.org/html/2603.05413v2
  (sentence buffer §4.5, streaming model §4.1, latency table §8, practical notes Appendix B)
- 0xkaz/realtime-voice-agent-demo README: https://github.com/0xkaz/realtime-voice-agent-demo
- 0xkaz backend pipeline/WebSocket handler: https://github.com/0xkaz/realtime-voice-agent-demo/blob/main/backend/app/main.py
- 0xkaz Inworld TTS adapter: https://github.com/0xkaz/realtime-voice-agent-demo/blob/main/backend/app/adapters/tts/inworld.py
- 0xkaz agent workflow doc: https://github.com/0xkaz/realtime-voice-agent-demo/blob/main/docs/agent-workflow.md
- Yogesh2072/streaming-voice-agent README: https://github.com/Yogesh2072/streaming-voice-agent
- Yogesh2072 chunker: https://github.com/Yogesh2072/streaming-voice-agent/blob/main/src/streaming_voice_agent/chunking.py
- Yogesh2072 pipeline: https://github.com/Yogesh2072/streaming-voice-agent/blob/main/src/streaming_voice_agent/pipeline.py
- Yogesh2072 jitter buffer: https://github.com/Yogesh2072/streaming-voice-agent/blob/main/src/streaming_voice_agent/audio_buffer.py
- Yogesh2072 CLI/interrupt handling: https://github.com/Yogesh2072/streaming-voice-agent/blob/main/src/streaming_voice_agent/cli.py
- Pipecat SentenceAggregator: https://github.com/pipecat-ai/pipecat/blob/main/src/pipecat/processors/aggregators/sentence.py
- Pipecat sentence matching (sentencex, list markers, quoted abbreviations): https://github.com/pipecat-ai/pipecat/blob/main/src/pipecat/utils/string.py
- Bella remote TTS (chunk splitter, sequential synthesis, playback queue, stop): local path
  `Bella/src/inference/remote_tts.py` (repo has no public GitHub remote for this file)
- Bella chunker tests: `Bella/tests/inference/test_remote_tts.py`
- Bella streaming spec: `tasks/streaming/spec.md`
