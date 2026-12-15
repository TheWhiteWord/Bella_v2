# RealtimeTTS streaming patterns — research note

Subject: `github.com/KoljaB/RealtimeTTS` (note the split: the text→sentence
layer is a separate package, `stream2sentence`).
Pinned sources: RealtimeTTS commit `febeab8d71007c184e4a1710db4b328c8e6c8a03`
(2026-12-14), `stream2sentence` 1.0.4 (PyPI/GitHub KoljaB/stream2sentence).

All line numbers refer to those pinned trees. Behaviour marked *measured* was
executed against the pinned code (token/char-by-char feeding, stubbed audio
device with real-time playback emulation), not inferred from docs.

---

## Interface to LLM streams

`TextToAudioStream.feed(text_or_iterator)` accepts a `str` or an
`Iterator[str]` and returns `self` (chainable). It appends the item to
`CharIterator.items`; nothing is parsed yet
(`RealtimeTTS/text_to_stream.py:334-345`).

`CharIterator` is the token→text adapter (`RealtimeTTS/threadsafe_generators.py:26-132`):

* Each item is either a `str` or an iterator of `str`; it yields **one
  character at a time**, so token boundaries never reach the splitter.
* If an item is an iterator, it unwraps OpenAI-style chunks:
  `choices[0].delta.content`, and tolerates `content=None` on the final
  chunk and usage chunks with no `choices` (test
  `tests/test_incremental_text_feed.py:120-131`).
* Empty strings are skipped (`if char:`); a role-only first chunk contributes
  nothing.
* It accumulates `iterated_text`, fires `on_first_text_chunk` on the first
  character and `on_last_text_chunk` on exhaustion, and can be cut short with
  `immediate_stop` (`stop()`), which is distinct from normal exhaustion.
  `on_character` fires per character and appends to `generated_text`
  (`:1116-1128`), i.e. the transcript is the character stream, not tokens.

There are two dispatch modes in `play()` (`text_to_stream.py:644-691`):

1. `engine.can_consume_generators` is True → the engine receives
   `self.char_iter` directly and pulls characters itself; **no sentence
   splitting happens**.
2. Otherwise → the sentence path described below.

As of the pinned commit, mode 1 is dormant: `BaseEngine.can_consume_generators`
defaults to False and `camb_engine`, `elevenlabs_engine` and `higgs_engine`
all explicitly set it False; ElevenLabs' generator implementation is commented
out (`engines/elevenlabs_engine.py:274-277`). Only `inflect_engine` sets
`preload_sentence_tokenizer = True`. So in practice every current engine is
sentence-based: the LLM token stream is flattened to characters, cut into
sentences, and each sentence is passed to `engine.synthesize(sentence,
sentence_count)`.

The engine contract (`engines/base_engine.py:279-360`) is:

```python
def synthesize(self, text: str, sentence_count: int = 0) -> bool   # True = success
def get_stream_info(self) -> (format, channels, rate)
self.queue          # unbounded queue.Queue of raw audio bytes (what the player reads)
self.timings        # queue of TimingInfo(start, end, word) for word highlighting
self.stop_synthesis_event  # multiprocessing.Event, set by engine.stop()
```

Engines push audio bytes into `self.queue` and return True/False; the player
consumes that queue. There is no callback-based "here is audio" contract in the
live path — the queue *is* the interface. Compressed/MP3 engines use a
`paCustomFormat` with `channels=-1, rate=-1` and are piped to `mpv`
(`stream_player.py:196-246`).

The documented usage pattern is provider-neutral: wrap the LLM stream so it
yields only text, skip empty chunks, and let RealtimeTTS cut sentences
(`docs/llm-streaming.md`). Tool-call/role/metadata events are the caller's
responsibility; the library does not inspect them. `play_async()` feeds and
returns so an agent loop can continue; `stop()` + `feed(new)` + `play_async()`
is the documented interrupt/replace pattern.

Pipeline (sentence mode), single worker:

```
LLM iterator → CharIterator (chars) → AccumulatingThreadSafeGenerator
  → stream2sentence.SentenceSplitter (sentences)
  → _synthesis_chunk_generator (optional grouping by buffered seconds)
  → sentence_queue (unbounded) → synthesize_worker thread
  → engine.synthesize(sentence) → engine.queue → StreamPlayer → device
```

`play()` is synchronous and blocks until synthesis and playback finish;
`play_async()` runs it in a daemon-ish thread (`play_thread`) and guards
re-entry with `play_lock`.

---

## Sentence-boundary detection

The splitter is `stream2sentence.SentenceSplitter`
(`stream2sentence.py:555-1151`; public wrapper `generate_sentences`,
:370-550). Note on terminology: the task's "StreamIntent" does not exist as a
symbol in the current package or in the `stream2sentence` repository history
(`git log -S "class StreamIntent" --all` is empty); the sentence-intent/buffer
object is now `SentenceSplitter`, with a separate `QuickYieldBoundaryDetector`.
Treat "StreamIntent" as that concept, not a class name.

Two mechanisms, in priority order.

### 1. Quick yield (low-latency first fragment)

After each character, if the buffer ends on a configured fragment delimiter
and `len(buffer) > minimum_first_fragment_length` and
`quick_yield_single_sentence_fragment` is on, the delimiter is classified
(`stream2sentence.py:903-971`):

```python
if self.is_first_sentence and len(self.buffer) > self.minimum_first_fragment_length \
        and self.quick_yield_single_sentence_fragment:
    if self.buffer[-1] in self.sentence_fragment_delimiters:
        boundary_position = len(self.buffer) - 1
        action = self.quick_yield_boundary_detector.classify(
            self.buffer, boundary_position)
        if action == HOLD:
            self.pending_quick_yield_boundary = boundary_position
            continue
        if action == REJECT:
            continue
        if self._is_quick_yield_terminal(boundary_position):
            self.pending_quick_yield_boundary = boundary_position
            continue
        if self._is_quick_yield_pre_terminal_closing_mark(boundary_position):
            self.pending_quick_yield_boundary = boundary_position
            continue
        ... yield text[:boundary_end+1] ...
```

Semantics of the tri-state:

* `SPLIT` — safe to emit now (text through the terminator and any following
  closing quotes/brackets).
* `HOLD` — not enough context yet (e.g. terminator at the very end of the
  buffer, or an ambiguous abbreviation that might be extended). Wait for the
  next character and re-classify; `pending_quick_yield_boundary` remembers the
  position.
* `REJECT` — definitively not a boundary (e.g. "Dr.", "U.S.", a hyphen inside
  a word). Keep buffering.

Closing marks are absorbed (`_QUICK_YIELD_CLOSING_MARKS = "\"')]}”’»›"`),
so `"Hello."` yields with the quote intact. A pre-terminal closing mark
(`)`, `]`, `}`) waits for the real terminator after it.

### 2. Conservative full re-tokenization (all later sentences)

When the buffer exceeds `minimum_sentence_length + context_size`
(default 10 + 12 = 22 chars), the whole buffer is tokenized with the selected
tokenizer, short sentences are merged, and all but the last sentence are
emitted (`:976-1111`):

```python
context_ready = len(self.buffer) > self.minimum_sentence_length + self.context_size
...
sentences = _tokenize_sentences(self.buffer, ...)   # rule-based / nltk / nltk+rule-based / stanza
# merge any sentence shorter than minimum_sentence_length into the next one
if len(sentences) > 2 or (last_delimiter_position in context_window):
    for sentence in sentences[:-1]:
        yield sentence
    self.buffer = sentences[-1]     # hold the last sentence; re-add a trailing space if present
```

So the **last sentence is always held** until another boundary appears or
`flush()` runs at EOF — a one-sentence lookahead. Measured on a continuous
stream: emission lag was 10–60 ms (essentially one token), because the next
sentence arrives quickly; with a 250 ms gap between sentences the lag grew to
the gap length. The final sentence is only emitted at flush/end.

`flush()` (`:1113-1151`) tokenizes the remaining buffer, accumulates short
sentences while the running total is below `minimum_sentence_length`, yields
when it reaches the minimum, and yields any leftover. Nothing is dropped.

### Boundary rules (the detector)

`QuickYieldBoundaryDetector.classify(buffer, delimiter_index, next_char)`
(`quick_yield_boundary.py:1221-1248`) dispatches on the character:

* `\n`, `。`, `！` → `SPLIT` unconditionally.
* `!` → punctuation-name check (e.g. "Yahoo!", "Guess?", "Jeopardy!",
  "Who?" + fixed continuations) then terminal-continuation check, else `SPLIT`.
* `?` → same, plus URL-aware: inside a `://` token, `HOLD` at end of buffer,
  `REJECT` if the token continues, else `SPLIT`.
* `)`, `]`, `}` → `REJECT` if they close a bracket opened earlier in the buffer
  (`_closes_bracketed_value`), else `SPLIT`.
* `.` → abbreviation/initialism/date/time/legal/company logic, else `SPLIT`
  (full detail below).
* `,` → `REJECT` if the preceding non-closing char is a terminal mark, or if
  the preceding char is a digit and (the current token contains `:` or the next
  char is a digit); otherwise `SPLIT`.
* `:` → `REJECT` if the preceding char is a token char or `: / ]` and the next
  char continues the token; otherwise `SPLIT`.
* `-` → `HOLD` at end of buffer, `REJECT` if the next char continues the token
  (hyphenated word), else `SPLIT`.
* anything else → `SPLIT`.

The period logic is the bulk of the package (`:1286-1316` plus ~1200 lines of
tables): match a known abbreviation against the token before the period
(single-token abbreviations like `dr.`, `fig.`, `jan.`; ambiguous ones like
`u.s.`, `a.m.`, `etc.`; dotted initialisms `u.s.`/`d.c.`; legal citations;
company suffixes; title chains; time zones; weekday/month dates; scientific
epithets; surname particles `van`/`von`/`de`; lowercase vs uppercase styled
initials). Ambiguous abbreviations then inspect the *next* token: a capitalized
strong sentence starter (`He`, `They`, `This`, …) or a number forces `SPLIT`,
while a lowercase/digit continuation forces `REJECT`; incomplete tokens give
`HOLD`. `_classify_terminal_continuation` (`:1338-1353`) is the catch-all: it
skips further terminal marks, closing marks and spaces, then returns `REJECT`
if the next visible character is lowercase or a comma, else `None` (i.e. allow
a split).

**Verified behaviour that matters for a reimplementation** (measured with the
pinned package, char-by-char):

| Input | Result |
|---|---|
| `alpha beta gamma delta. epsilon zeta eta theta.` | **1 chunk** (lowercase continuation ⇒ no split) |
| `alpha beta gamma delta. Epsilon zeta eta theta.` | 2 chunks |
| `delta! epsilon` / `delta? epsilon` (lowercase after) | 1 chunk; with capital → 2 |
| `alpha beta gamma delta.\nepsilon zeta eta theta.` | 1 chunk (newline does not force a split before lowercase) |
| `alpha beta gamma delta.Epsilon zeta eta theta.` (no space) | 1 chunk (`_continues_token` sees an alphanumeric and rejects) |
| `Wait... what? Yes! Okay.` | `Wait... what?` / `Yes! Okay.` (ellipsis before lowercase held; `Yes!` before capital split) |
| `Version 1.2.3 is out. It works. Use 1.5 GB of RAM.` | `Version 1.2.3 is out.` / `It works. Use 1.5 GB of RAM.` |
| `Dr. Smith went to the U.S. capital. He said it was fine.` | 2 chunks (abbreviations held) |
| `Hi. This is a longer second sentence here.` | 1 chunk (`Hi.` is 3 chars < 10, merged) |
| `One. Two.` | 1 chunk (both < 10 chars, merged at flush) |
| `Done. Now` | 1 chunk at EOF (tail flushed) |

The practical consequence: the default detector is **case-sensitive and
whitespace-sensitive**. It assumes sentence-case prose and a space after the
terminator. LLM output that is lowercase after a full stop, or run-together
(`...done.Next`), will be emitted as one very long sentence. A reimplementation
should make the "does a lowercase continuation split?" policy explicit and
configurable rather than inheriting it.

Tokenizer options: `rule-based` (the detector above), `nltk`
(`nltk.tokenize.sent_tokenize`), `nltk+rule-based` (consensus: offsets produced
by both, plus rule-based offsets promoted when
`is_high_confidence_sentence_boundary` says so), or `stanza`
(optional extra). Default in `TextToAudioStream` is `"nltk+rule-based"`.
`never_split_numbers=True` treats a bare digit token ending in `.` as
non-boundary.

Other knobs: `auto_context` yields a confirmed boundary before the full
context delay when the detector and tokenizer agree; `fragment_lookahead_words=N`
waits for N completed words before a soft delimiter (e.g. comma) becomes
eligible, preferring a confirmed full-sentence boundary, and flushes normally
if the stream ends first. Both default to off in `play()`
(`fragment_lookahead_words=0`, `auto_context` not exposed there).

---

## Chunk sizing

Defaults from `play()` / `play_async()`
(`text_to_stream.py:529-557`):

| Parameter | Default | Meaning |
|---|---|---|
| `minimum_sentence_length` | 10 | Min characters for a non-first sentence; shorter ones are concatenated with the following sentence (+ a space) |
| `minimum_first_fragment_length` | 10 | Min characters before the first fragment can be emitted |
| `force_first_fragment_after_words` | 30 | Force-emit the first fragment after this many word-count units |
| `context_size` | 12 | Characters of context for boundary detection |
| `context_size_look_overhead` | 12 | Extra look-ahead for the last-delimiter window |
| `sentence_fragment_delimiters` | `.?!;:,\n…。—` | Soft delimiters that can trigger a fragment (includes `—`, `:`, `,`) |
| `buffer_threshold_seconds` | 0.0 | 0 = synthesize each sentence as it is ready; >0 = group while buffered audio exceeds the threshold |

Details that are easy to miss:

* The quick-yield length test is strict: `len(buffer) > minimum_first_fragment_length`,
  so exactly 10 characters does not qualify.
* `word_count` is incremented on **every whitespace character or fragment
  delimiter** (`:896-898`), not per word token. With a stream whose chunks end
  in spaces this roughly tracks token count, but it is a character counter, so
  the "30 words" fallback can fire earlier/later than 30 dictionary words
  depending on formatting. Measured: a 14-token stream with a trailing space
  per token triggered the 30-unit force around 15 tokens.
* Short-sentence merging uses `temp_sentence += sentence + " "` and emits the
  merged string stripped (`:1020-1040`), so boundaries between merged sentences
  gain a space. At flush the same accumulation applies (`:1123-1141`).
* `_synthesis_chunk_generator` (`:1384-1448`) joins consecutive sentences into
  one synthesis string with a trailing space, and yields the remainder after
  the iterator ends. With `buffer_threshold_seconds > 0` it holds text while
  `player.get_buffered_seconds() >= threshold`; with 0 it yields per sentence.
  This is the only place text is grouped for a single `engine.synthesize`
  call, so it trades request count/latency for fewer TTS calls.
* Incomplete trailing text at end of stream: `flush()` emits it, merged with
  any preceding short sentence to satisfy the minimum length. There is no
  "incomplete" marker and no padding. If the stream is **stopped/cancelled**
  mid-sentence, the partial buffer is dropped (`stop()` calls
  `_create_iterators()`, which discards `char_iter`), so unspoken text is lost
  rather than flushed. That asymmetry (EOF flushes, interrupt discards) is
  worth mirroring deliberately.
* The last sentence before EOF is held by the normal path and then emitted by
  `flush()`; if the producer ends without `play()` finishing (e.g. an exception
  in the worker), the tail may not be flushed.

---

## First-audio strategy

First audio is the sum of (time to first fragment) + (engine latency for that
fragment). The library attacks the first term and moves setup off the critical
path; it cannot beat the engine's own latency.

1. **Emit the first fragment as soon as it is complete.** With
   `fast_sentence_fragment=True` (the `play()` default) and
   `minimum_first_fragment_length=10`, a first fragment of >10 chars ending in
   a classifiable delimiter is synthesized immediately — no need to wait for a
   full sentence or for the next sentence. Measured: tokens 20 ms apart,
   first token at t=0.000, first `engine.synthesize` at t=0.061 with the text
   `Hello there.` (11 chars) — i.e. the fragment was emitted as soon as its
   period arrived, ~60 ms after the first token, and the engine was called
   once per sentence in order.
2. **Fallback bounds.** If no delimiter arrives, the first fragment is forced
   at `force_first_fragment_after_words` (30) on whitespace, and at EOF by
   `flush()`. `fast_sentence_fragment=False` disables the quick path, so the
   first sentence waits for the normal full-sentence path (still emitted once
   the following text is available).
3. **Per-sentence quick yield is a separate flag.** `play()` defaults
   `fast_sentence_fragment_allsentences=False`; `play_async()` defaults it to
   True (`docs/feed-and-playback.md`). With it on, every sentence is quick-yielded
   as soon as the next character arrives after its terminator (measured: emission
   at the boundary, not one sentence later); with it off, later sentences use
   the conservative path and can lag by roughly one sentence of input when the
   stream is gapped.
4. **Lazy import / preload.** `stream2sentence` is imported on first use
   (`_get_stream2sentence`, `text_to_stream.py:35-42`). Because that import
   (and NLTK data init) can dominate first-response latency, an engine can set
   `preload_sentence_tokenizer = True` and `load_engine` will import it when
   constructing the stream (`:279-285`, test
   `tests/test_sentence_splitter_preload.py`). `inflect_engine` opts in; the
   default stays lazy. A reimplementation should warm this at startup, not on
   the first utterance.
5. **Observability.** `_on_audio_stream_start` computes
   `time.time() - self.stream_start_time` when the first audio sub-chunk is
   written and logs "latency to first chunk", then calls
   `on_audio_stream_start` (`:1008-1020`). `first_chunk_played` gates the
   callback so it fires once, at the first device write, not the first queued
   chunk. If you need a number, instrument this rather than guessing.
6. `buffer_threshold_seconds` does not delay the first chunk (it gates later
   grouping), and `minimum_first_fragment_length` is the main knob that trades
   latency for synthesis quality: raising it to 25 (documented example) delays
   the first audio but gives the engine a fuller utterance.

Caveat: the measured 61 ms is with a fake engine that returns immediately; the
first-audio floor in production is the TTS provider's time-to-first-byte plus
any queueing, and the splitter cannot hide it.

---

## Cancellation and backpressure

### Cancellation

`stop()` (`text_to_stream.py:960-986`) does, in order:

1. `_alignment_generation += 1` (invalidates late alignment work).
2. `engine.stop()` → sets `engine.stop_synthesis_event`.
3. Sets every event in `self.abort_events` (one per `play()` invocation).
4. Cancels the decoded-audio queue if present.
5. If playing: `char_iter.stop()` (sets `immediate_stop`), `player.resume()`
   (unblocks the playback thread's pause loop), `player.stop(immediate=True)`.
6. Joins `play_thread`, then `_create_iterators()` to reset the text side.

`player.stop(immediate=True)` (`stream_player.py:704-748`) sets
`immediate_stop`, waits up to **15 seconds** for the playback thread, logs a
critical error and continues if the watchdog fires, then closes the device,
clears the buffer and clears the event. The playback loop breaks on
`immediate_stop` between sub-chunks (`_play_wav_chunk:634-635`).

Cooperative cancellation points:

* `synthesize_worker` checks `abort_event` at the top of its loop and breaks
  (`text_to_stream.py:731`, `:769`); the producer loop breaks too (`:850`).
* `_synthesize_with_decode` checks `engine.stop_synthesis_event` or any abort
  event and calls `decoder.cancel()` instead of `finish()` (`:1034-1050`).
* Engines that poll `stop_synthesis_event` inside their audio streaming loop
  (e.g. `camb_engine`, `higgs_engine`) abort the HTTP stream promptly.

Honest limitations:

* `stop()` joins `play_thread` with **no timeout**. If the current
  `engine.synthesize()` ignores `stop_synthesis_event` and blocks in a network
  read, `stop()` blocks too. The 15 s watchdog only covers the playback thread.
* The **LLM producer is not cancelled**. `char_iter.stop()` stops the consumer,
  but the underlying generator/HTTP response is abandoned, not closed; a
  blocking `requests`/iterator will keep the connection alive unless the client
  supports cancellation. For a voice assistant, thread the interrupt into the
  LLM client (cancel the task/request, or close the response) — stopping the
  TTS side alone leaks the producer.
* Text already accepted but not yet synthesized is not spoken after an
  interrupt, and the partial in-flight sentence is discarded (see chunk sizing).
  If you need "say everything already received", you must flush before stopping.
* `pause()`/`resume()` only control the playback thread; synthesis continues,
  so the audio queue grows while paused (no pause-aware throttling).

### Backpressure

There is **no bounded queue** anywhere in the live path:

* `BaseEngine.queue = queue.Queue()` — unbounded (`base_engine.py:57`).
* `sentence_queue = queue.Queue()` in `play()` — unbounded
  (`text_to_stream.py:726`), filled by the main loop ahead of the synthesizer.
* The audio player reads with `get_from_buffer(timeout=0.05)` and blocks in the
  device `write`, so the *playback thread* can block, but that does not
  propagate to the producer.

The intended feedback is `buffer_threshold_seconds` in
`_synthesis_chunk_generator` (`:1419-1423`): before yielding the next
synthesis chunk, read `self.player.get_buffered_seconds()` and hold the text
while the buffer is at or above the threshold. In principle that throttles the
producer at the watermark.

**In practice it does not engage.** `AudioBufferManager.total_samples` is only
incremented in `add_to_buffer` (`stream_player.py:384-392`) and decremented in
`get_from_buffer` (`:422-427`); `add_to_buffer` is never called anywhere in the
package (grep: definition only), because engines put audio directly into
`engine.queue`. So `get_buffered_seconds()` returns 0 before playback and then
goes negative as chunks are dequeued, making `buffered < threshold` always
true. Measured with an instant producer, 10 sentences × 1.2 s of audio emitted
per sentence (faster than real time), real-time playback emulation:

| `buffer_threshold_seconds` | producer finished | max audio queue depth | play time |
|---|---|---|---|
| 0.0 | 0.15 s | 5 | 7.36 s |
| 0.5 | 0.01 s | 5 | 7.22 s |
| 1.0 | 0.01 s | 5 | 7.22 s |

At every threshold the producer ran to completion in ~0.01–0.15 s while ~6 s
of audio sat queued — i.e. no throttling, and unbounded memory growth if the
LLM outpaces the speaker. (Separate, real throttling exists only when the
bottleneck is synthesis vs. playback in the other direction: the audio buffer
drains, the threshold trips, and the producer is allowed ahead — but with the
counter broken that distinction is moot.)

Design implications for our cascade:

* Use a genuinely bounded queue (or a byte/sample watermark you maintain
  yourself: increment on enqueue, decrement on dequeue, or `qsize × chunk
  duration`) and block the LLM/producer side at a high-water mark.
* Cap the sentence queue as well; a fast LLM plus a slow TTS will otherwise
  accumulate text (and transcript memory) even after audio backpressure is
  fixed.
* Treat `buffer_threshold_seconds` as unavailable unless you reimplement the
  counter; measure queue depth and time-to-first-audio instead.
* Consider a small explicit prebuffer (e.g. 200–400 ms of audio) to absorb
  TTS jitter, but make it bounded and observable.

---

## Patterns worth reimplementing in our cascade

* **Flatten tokens to characters at the edge, then treat text as a character
  stream.** Unwrap provider deltas (`choices[0].delta.content`), skip `None`/
  empty chunks, and keep a separate transcript accumulator. Token boundaries
  are irrelevant to synthesis; this keeps the splitter engine-agnostic.
* **Two-tier splitter: cheap fast path first, conservative re-tokenization
  second.** Quick-yield the first fragment on a classifiable terminator; only
  re-tokenize the whole buffer once it exceeds `min_length + context`, and
  always hold the last sentence. This gives low first-audio latency without
  running a tokenizer on every token.
* **Tri-state boundary classification (`SPLIT`/`HOLD`/`REJECT`) with a
  pure `classify(buffer, index, next_char)` function.** `HOLD` is the key
  streaming idea: wait exactly one more character instead of guessing, then
  re-classify. Keep the function pure and testable on (buffer, index, next
  char) — the package's own tests do this.
* **Abbreviation/initialism/date/time/legal/company tables, not a regex for
  periods.** The value is in the negative cases (`Dr.`, `U.S.`, `etc.`,
  `1.5`, `Jan. 5`, `D.C. Circuit`); ship a curated table per language and a
  `never_split_numbers` switch. Version-control the tables with tests.
* **Make the case/whitespace policy explicit.** The default refuses to split
  before a lowercase continuation or without whitespace after the period
  (measured). Decide whether your LLM output is sentence-case; if not, add a
  configurable "split on `. ` regardless of case" mode, or you will emit
  multi-sentence monsters as one utterance.
* **Minimum-length merging with a space, separate first-fragment threshold,
  and a word-count force-fallback.** Merge short sentences (`<10` chars) with
  the next; use a smaller threshold for the first fragment; force-emit after
  N units so a stream with no punctuation still starts speaking. Log when the
  force-fire path triggers — it is a latency/quality trade, not a free win.
  Note the counter counts whitespace/delimiter characters, not words.
* **Include closing quotes/brackets in the emitted fragment** and never emit a
  dangling terminator; absorb `)]}"’` after `.?!` so the TTS does not start a
  sentence with a quote mark.
* **Separate the splitter thread from the synthesis worker, with a queue, and
  implement engine fallback**: on `synthesize() == False`, switch to the next
  engine, restart the player, re-apply the active voice, and retry the
  sentence (`text_to_stream.py:767-840`). This is a working pattern for
  multi-engine resilience.
* **Insert silence by delimiter class**: sentence-final `.?!` → sentence
  silence; `;:,`/newlines → comma silence; otherwise default
  (`text_to_stream.py:787-798`). Cheap, and it fixes rhythm better than a
  fixed gap.
* **First-audio engineering: preload the tokenizer/import at startup, log
  time-to-first-audio at the first device write, and expose
  `minimum_first_fragment_length` and the per-sentence quick-yield flag as
  tunable latency knobs.** Measure with a fake or local engine before
  tuning against a remote TTS.
* **Cancellation must cover the producer.** Use one cooperative event checked
  inside the engine's stream loop, stop/close the LLM request, join with a
  timeout, and explicitly decide the fate of the unspoken tail (discard on
  barge-in, flush if the interruption is not final). Do not rely on
  `join()` without a timeout.
* **Backpressure: bounded queues plus a real watermark.** Maintain your own
  buffered-sample/byte counter incremented on enqueue and decremented on
  dequeue (or use `maxsize` and `put(block=True)`), apply a high-water mark
  to the producer, and cap the sentence queue. Verify with an instant producer
  and a slower speaker that the producer actually blocks — the obvious
  "check the buffer before producing" pattern can silently no-op if the
  counter is never updated.
* **Chunk seams**: apply short fade in/out (~10–15 ms) and trim leading/trailing
  silence windows (~5 ms detection, 15–50 ms extra) per synthesized chunk to
  avoid clicks and dead air at sentence boundaries
  (`base_engine.py:43-55, 84-122, 148-222`).
* **Emit one synthesis unit per sentence by default**, and only group when you
  have measured a real benefit (fewer provider requests vs. later first audio
  for the grouped text). Grouping also changes what a fallback engine retries.

---

## Sources (URLs)

* RealtimeTTS repository (pinned commit `febeab8d71007c184e4a1710db4b328c8e6c8a03`,
  2026-12-14): https://github.com/KoljaB/RealtimeTTS
* `RealtimeTTS/text_to_stream.py` — feed/play, sentence wiring, synthesis
  worker, `_synthesis_chunk_generator`, `stop`:
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/RealtimeTTS/text_to_stream.py
* `RealtimeTTS/threadsafe_generators.py` — `CharIterator`,
  `AccumulatingThreadSafeGenerator`:
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/RealtimeTTS/threadsafe_generators.py
* `RealtimeTTS/stream_player.py` — `AudioBufferManager`, `StreamPlayer`,
  immediate stop/watchdog:
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/RealtimeTTS/stream_player.py
* `RealtimeTTS/engines/base_engine.py` — engine contract, queues, events,
  silence trimming:
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/RealtimeTTS/engines/base_engine.py
* `stream2sentence` repository (source of the splitter and boundary detector):
  https://github.com/KoljaB/stream2sentence
* `stream2sentence` 1.0.4 on PyPI:
  https://pypi.org/project/stream2sentence/1.0.4/
* `stream2sentence/stream2sentence.py` — `SentenceSplitter`, `flush()`:
  https://github.com/KoljaB/stream2sentence/blob/main/stream2sentence/stream2sentence.py
* `stream2sentence/quick_yield_boundary.py` — `QuickYieldBoundaryDetector`:
  https://github.com/KoljaB/stream2sentence/blob/main/stream2sentence/quick_yield_boundary.py
* RealtimeTTS docs, LLM streaming:
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/docs/llm-streaming.md
* RealtimeTTS docs, feed and playback (parameter table, `play_async` defaults):
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/docs/feed-and-playback.md
* RealtimeTTS tests used as behavioural evidence:
  * `tests/test_em_dash_fragments.py` (em-dash fragment)
    https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/tests/test_em_dash_fragments.py
  * `tests/test_sentence_splitter_preload.py` (preload vs lazy import)
    https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/tests/test_sentence_splitter_preload.py
  * `tests/test_incremental_text_feed.py` (incremental feeds, OpenAI chunk
    shapes, stop semantics)
    https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/tests/test_incremental_text_feed.py
* Dependency declaration pinning the splitter: `requirements.txt:1-2`
  (`stream2sentence[nltk]>=1.0.4`, commented as "the core of RealtimeTTS"):
  https://github.com/KoljaB/RealtimeTTS/blob/febeab8d71007c184e4a1710db4b328c8e6c8a03/requirements.txt

Local measurement scripts (scratch, not part of the repo) exercised the pinned
`stream2sentence` 1.0.4 and `TextToAudioStream` with stubbed audio:
`probe_splitter.py`, `probe2.py`, `probe_mini.py`, `probe_case.py`,
`probe_lookahead.py`, `probe_continuous.py`, `probe_bp2.py`. Results quoted
above are from those runs.
