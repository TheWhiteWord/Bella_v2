# Turn-taking — implementation notes

Log of deviations and essential findings, appended by the agent as work
progresses. Entries come in exactly two kinds:

- **Task entries** (`### PHnTSKm — name`): filed under an *existing*
  task of the current phase — precise findings for that task.
- **Phase-level entries** (`### PHn (phase-level, forward-looking)`):
  filed when a task completes and the finding concerns a *future* phase
  whose tasks do not exist yet. When the next phase is tasked, its writer
  must read and incorporate these entries first.

The agent executing a task reads: entries for THAT task, plus
phase-level entries of its own phase and every earlier phase.

Cross-feature entries from the streaming feature that this feature
consumes (context, already incorporated into the spec):

- Interrupt caller recipe (streaming PH4, phase-level): epoch + stop +
  `cancel_turn_task` — everything else is inside the streaming code.
- Jev cls under quartet load: median 28 ms, p95 36 ms, max 52 ms —
  the latency budget is measured, not assumed.

## PH1 — Jev decision client

### PH1 (phase-level, forward-looking)

- **Synthetic audio is NOT a discrimination test — PH2 must use real
  mic captures end to end.** Live smoke (2026-12-16): a 220 Hz sine
  tone scored p=0.037 and 0.5 s of digital zeros p=0.197 on "Is anyone
  speaking in this audio?" — the tone scored BELOW silence. Jev
  judges content, not energy: a synthetic tone is not speech, and
  digital zeros are not captured room silence (the assessment's real
  probe scored silence 0.004). Two consequences for PH2: (a) the
  harness's stage-1 corpus and threshold tuning must run on real
  headset captures only; (b) the go/no-go baseline for "no speech"
  windows must be measured, not assumed near zero — digital silence
  sits at ~0.2, real captured silence may sit elsewhere.
- Accessors and URL resolution are ready for PH2's harness:
  `config.eou()`, `config.barge_in()` (default OFF),
  `config.jev_tasks_url()` (honors `BELLA_JEV_BASE_URL`). The
  harness runs outside the app, so it should set the override or call
  `jev_client.decide` directly.

### PH1TSK2 — jev_client transport

- **URL resolution moved into TSK2** (boundary shift, final brief has
  the detail): `config.jev_tasks_url()` exists — `BELLA_JEV_BASE_URL`
  override + plane-root derivation. PH1TSK3 = flag accessors only.
- `_post(url, payload, timeout)` is the transport seam: PH3's decider
  tests and PH4's detector tests can simulate server failures
  (malformed body, wrong schema, delays) without the mock growing
  knobs for each — monkeypatch `jev_client._post`.
- The mock grew `JEV_TASK_DELAY_S` (handler sleep) for real-HTTP
  timeout tests; the threaded server means only that request stalls.

### PH1TSK3 — accessors + live smoke

- **The live smoke FAILS on a cold Jev** (seen 2026-12-17): the smoke's
  0.5 s decide timeout is shorter than the 2.4 s cold load, so the
  first invocation after a plane start fails and the rerun passes.
  Consequences: (a) warm Jev BEFORE any timing-sensitive live work
  (PH2TSK3 does; now validated as necessary, not polite); (b) PH5's
  degradation story ("Jev unreachable -> fallbacks") must include
  cold-start latency — an EOU decision on a cold model is a decision
  TIMEOUT (falls back to the timer), not an error to crash on.

### PH1TSK1 — mock /v1/tasks/run route

- **Response parse path has a `data` level** (survey §1.3, easy to
  miss from the assessment's summary): P(true) lives at
  `custom_schema_output.data.answers[question_id].noul` — NOT
  directly under `custom_schema_output.answers`. PH1TSK2's parser
  and its tests must use the full path.
- **URL-resolution seam for PH1TSK2/3**: the plane serves the route
  at `{plane_root}/upstream/qwen_audio_jev/v1/tasks/run` (plane_root
  = BELLA_BASE_URL minus its `/v1` suffix), but the mock serves it
  directly at `{mock}/v1/tasks/run`. The client needs a resolvable
  URL with an override (e.g. a `BELLA_JEV_BASE_URL` accessor or a
  client argument) so offline tests point at the mock without
  faking the upstream path shape. Decide in PH1TSK2, document in the
  config docstring in PH1TSK3.
- The mock records request bodies even on 400s — client error-path
  tests can assert what was sent, not just the status.

## PH2 — Spike C: real-audio evaluation

### PH2 (phase-level, forward-looking — parameters the next phases MUST incorporate)

- **PH3 (EOU) parameters, measured** (spike-c-evaluation.md): EOU
  threshold **0.5** (sweep flat 0.3-0.7 — pick the midpoint), candidate
  delay **0.4 s**, poll interval **0.4 s**, force ceiling **5 s**,
  question tail **8 s**. Baseline result: Jev 1/9 premature vs timer
  8/9, turn-end 0.4 s vs 1.5 s. Commit sources: timer | eou |
  eou-force. Cold Jev = decision timeout -> timer fallback.
- **PH4 (barge-in) detector verdict, user decision 2026-12-17:
  all-in Jev, turn-seeking question.** Parameters: question "Is the
  speaker trying to interrupt and take the turn?", window **1.0 s**,
  hop **0.5 s**, threshold **p >= 0.6**, **3 consecutive windows**.
  Known costs (recorded, spec provision): reactions 2/9 takes
  (~8%/reaction), interrupts 5/7 (self-correcting), median latency
  1.17 s. Silero contingency CLOSED — presence-only triggers fire on
  9/9 reaction takes; intent is the only measured separator.
- **PH5 live-tuning note**: the two reaction false-fires were
  dense/long takes; if they are sustained laughter, consecutive 4
  trades latency for reaction safety (untested — grid must include
  consecutive 3/4 in future runner runs).
- The plain-VAD question still has value as a DEBUG trace signal
  (presence per window) even though it must not drive the trigger.

### PH2TSK2 — evaluation runner

- **Corpus contract is 16 kHz mono int16** — the runner asserts it.
  Mic captures are 16 kHz by construction; the playback STORY is
  24 kHz (TTS rate) and will fail loudly if dropped in as a corpus
  file (that is the contract working, not a bug). PH2TSK3: corpus
  takes come only from `record_corpus.py`.
- **webrtcvad rejects steady tones entirely** (3/66 frames at
  aggressiveness 3) and 5 Hz amplitude dips break its 10-frame
  debounce — the self-test's synthetic speech is 6 Hz-modulated,
  formant-shaped noise (66/66, full runs). Relevant only to the
  self-test; real corpus audio is the user's voice.
- **Decision-count estimate for the real session (PH2TSK3)**:
  stage 2 ~ 180 EOU polls (10 turn + 8 pause takes, ~7-11 polls
  each); stage 1 ~ 8,000-9,000 window decisions with the default
  window configs (19 playback takes, ~140-430 windows each, 2
  questions). At the measured 28 ms median that is roughly
  4-5 minutes of plane time — run it once; `--reuse` then re-runs
  any sweep offline. `--limit` exists for trial runs.
- The runner's window truth uses >= 3 voice frames per window
  (stray single frames at aggressiveness 3 are not user speech);
  the EOU simulation uses the app's exact 10-frame debounce.

## PH3 — Stage 2: Jev EOU endpointing

### PH3TSK1 — jev decider module

- **`eou.force` is a fifth trace kind** (spec piece 4 listed four):
  force-commits trace `eou.force` (source, silence_s, no query
  fields) at the moment of the ceiling decision — distinct from
  `turn.commit`, which PH3TSK2's recorder emits at the actual stop
  with the copied `CommitDecision.source`. PH5 trace-panel work and
  the acceptance walkthrough must render both.
- **Decider does not catch transport errors by design** — the
  fallback is one policy in one place (the recorder, PH3TSK2). The
  force ceiling, however, needs no query, so it fires even with the
  endpoint dead; under recorder fallback (timer at 1.5 s) it is
  unreachable in practice — harmless, do not "fix".
- Tests monkeypatch `jev_client.decide` (attribute lookup is at call
  time in the decider module) — simpler than the `_post` seam for
  policy-level tests; `_post` remains the seam for wire-level ones.

### PH3TSK2 — recorder candidate policy

- **`eou.fallback` is a sixth trace kind** (with PH3TSK1's
  `eou.force`): emitted the moment a decider call raises (error
  field carries repr truncated to 120 chars). PH5 trace-panel work
  must render it; acceptance's "trace records the fallback" maps to
  this event + the subsequent `turn.commit source="timer"`.
- **In-flight decision race is one decision wide (~30-50 ms)**: the
  stream loop awaits the decider before reading more frames, so a
  commit that lands while the user resumed speaking cannot be
  detected — same race class as today's fixed timer (post-roll 0.3 s
  absorbs it). Not fixable without parallel frame reads; not worth
  it at 30 ms median decision latency.
- **Fallback commits as soon as the silence clock passes
  BELLA_TURN_SILENCE** — if the decider held past 1.5 s and THEN
  failed, the timer commits on the very next chunk. This is the
  fallback discipline working, not a bug; PH5's degradation check
  will see `eou.fallback` immediately followed by
  `turn.commit source="timer"`.
- The energy debug line still shows `Silence: X/BELLA_TURN_SILENCE`
  while the decider is attached (cosmetic; the candidate clock is
  0.4 s, not 1.5 s). Known cosmetic debt for the live session.

### PH3TSK3 — loop wiring + Jev warmup

- **Jev warmup uses a 30 s timeout, not the 0.5 s decide default**:
  the goal is letting the cold 2.4 s load COMPLETE at startup (same
  philosophy as the tts/chat/stt warmups) instead of surfacing as a
  decision timeout mid-conversation. Runtime deciders keep the 0.5 s
  default; a warmup failure logs and continues (flags ON must never
  block startup — the fallbacks are the product).
- **`attach_turn_taking(recorder)` is the PH4 wiring seam**: PH4's
  monitor mode extends this helper (barge-in detector + recorder
  mode), keeping the recorder generic and the flags in one place.
- The warmup question is the plain-VAD one (side-effect-free on
  silence); the answer is discarded, only the load matters.

### PH3 (phase-level, forward-looking — old-pipeline policy, user direction 2026-12-17)

- **The prebuilt audio pipeline (buffered_recorder, audio_session_manager)
  is old code and is NOT a constraint on the design.** PH4's writer and
  implementer must not contort new mechanics to fit old shapes: where
  monitor mode, the interrupt detector, or utterance routing come out
  simpler by restructuring or DELETING part of the old path (the
  100 ms last_recording polling seam and the paused-recorder discipline
  are the prime suspects), do that instead of adapting around it.
  Two guard rails, per the user's "making sure that is the case":
  (a) any simplification keeps the regression suite green and flag-OFF
  behavior identical to main — or is an explicit, traced, tested change;
  (b) a live check covers what tests cannot (feel, latency under load).

### PH3 (phase-level, forward-looking — live smoke 2026-12-17, BELLA_EOU=1)

- **Live smoke result (7 turns, plane warm, real mic): 7/7 commits
  `source=eou`, zero timer fallbacks, zero force-commits.** End-of-
  turn latency 0.43-0.46 s on 6/7 turns (vs the fixed 1.5 s timer);
  Jev decisions 12.8-25 ms live under quartet load. "Jev warm in
  0.0s" — the 30 s-timeout warmup landed instantly on an
  already-loaded model (expected).
- **One turn committed at 2.03 s of silence — slower than the fixed
  timer on that turn**: a list-style request ending "...something
  funny and cute." held 4 polls (p 0.04-0.07) before flipping to
  0.978 at poll 5. Jev weighted the continuable-sounding ending
  against the accumulating silence. Not a bug — hold semantics
  applied to a genuinely continuable prosody (the timer would have
  cut a speaker who continued there) — but PH5 must watch how often
  this "prosody says maybe-more" class delays normal turns, and
  whether it feels bad live.
- **The thinking-pause path was NOT exercised live**: no candidate
  fired during speech on any turn (no >= 0.4 s mid-sentence pause
  occurred in the smoke). Pause-hold is offline-tested only; PH5's
  live session MUST include deliberate 2-4 s mid-sentence pauses.
- **"Mhm." as a standalone LISTENING turn committed at 0.46 s
  (p 0.778)** — correct behavior: in the listening state a
  backchannel IS the user's turn. Distinct from PH4's reaction class
  (backchannels DURING playback, which must NOT interrupt).

### PH3 (phase-level — live smoke 2, 2026-12-17: thinking-pause test)

- **Thinking-pause hold CONFIRMED LIVE.** Deliberate-pause turn
  ("Hi Bella, listen. Can you tell me a short story? I don't know.
  Let's say about a sailor, very very short."): FOUR separate
  mid-sentence silence stretches raised NINE candidates; Jev held
  every one (p 0.001-0.06, decisions 13-19 ms) — no cut anywhere —
  and committed at 0.43 s once the user actually finished
  (p 0.935). Transcript complete. The 1.5 s timer would have cut
  the two ~1.2-1.6 s stretches at least once. Follow-up turn
  committed first-poll at 0.43 s (p 0.737). Zero fallbacks,
  zero force-commits, 11/11 queries healthy.
- This closes the first smoke's gap ("pause path not exercised
  live"); the earlier NOTES entry stands only for its latency
  observation (the 2.03 s continuable-ending turn).
- **Live confirmation beats offline proof here**: the multi-stretch
  hold pattern (4 pauses, mixed lengths, natural speech) is
  exactly the corpus `pause` class transplanted into the real loop.

### PH4 (phase-level, forward-looking — reversibility stance, user direction 2026-12-17)

- **The dev branch is the revert: "flag OFF = byte-for-byte main" is
  NOT a permanent contract.** Flags exist for development (A/B
  measurement, bug isolation) and runtime degradation (Jev-down ->
  timer), not as a forever-preserved second implementation. After
  PH5 acceptance decides shipping defaults, dead paths may be
  DELETED rather than maintained; nothing in PH4 may be contorted
  to keep old paths permanently switchable. Until acceptance the
  flag-off paths must still work (they are the measurement
  baseline), but simplicity beats switchability when they conflict.
- Combined with the earlier old-pipeline entry: PH4 has full
  freedom to restructure or delete recorder/session-manager code
  where the barge-in design comes out simpler.

### PH4TSK1 — monitor mode

- **Harvest returns a CALLER-OWNED file path, not `last_recording`**:
  `resume_session()` calls `recorder.reset_state()` which deletes the
  temp file and clears `last_recording` — a harvested clip cannot ride
  the ASM polling seam (PH4TSK3's pending-input route exists for
  exactly this reason). PH4TSK3 must DELETE the harvested file after
  transcription — nothing else will.
- Monitor mode never sets `voice_detected`, so the stream loop's
  finally-guard (`if self.voice_detected and self.is_recording`) does
  NOT auto-save if parec dies mid-monitor — the monitored audio is
  silently lost and the loop's degradation path handles the fallout.
  Harmless by design; noted so nobody "fixes" the guard for monitor
  mode and reintroduces clip commits during playback.
- `snapshot(seconds)` is now the general window accessor (the EOU
  tail snapshot delegates to it) — PH4TSK2's detector window_source is
  `lambda: recorder.snapshot(1.0)`.

### PH4 (phase-level — Fish Realtime1-ATD survey landed; research/fish-realtime1-survey.md)

- **PH2's verdicts are independently corroborated** by Fish Audio's
  production ATD design: presence-only triggers are the wrong
  instrument (their backchannel-vs-turn-taken distinction is
  content/intent, state-conditioned — exactly our turn-seeking
  question); the model scores and a deterministic policy commits
  (their aggregator + state machine + bridge = our decider/detector
  + loop). PH4TSK2's streak state machine mirrors their decode
  chain; no parameter changes warranted.
- **Two-stage barge-in is already in our design for free**: Fish
  starts the user segment at voice onset and stops playback only on
  accumulated intent (avoids clipping the first words). Our monitor
  mode captures continuously and the harvest trims to speech
  boundaries — same effect, no new work.
- **Stage-3 seed (future, NOT v1)**: their 8-token vocabulary
  (user silent/speaking/third-party + turn-taken/backchannel/eager/
  resumed/end, conditioned on asst-playing/idle) is the design
  reference for backchannels and reaction awareness; an explicit
  USER_REACTION question could later suppress the 2/9 reaction
  false-fires (tune with the cost matrix, not by assumption).
- **Telemetry pattern adopted**: their `rule`/`trigger` fields are
  why our traces carry commit sources (timer|eou|eou-force) and will
  carry interrupt rule fields.
- **Caution that applies to us**: their server README warns a turn
  detector next to a busy LM can miss its deadline — our Jev is
  co-located with chat/TTS by design; the measured 28 ms median/52 ms
  max under quartet load [A] is our evidence this holds; the
  degradation paths are the watchdog.

### PH4TSK2 — interrupt detector

- **Error-catching asymmetry is deliberate**: the EOU decider lets
  errors propagate (the recorder owns one fallback in one place);
  the interrupt detector catches in-module and calls on_degraded —
  because a PLAYBACK turn must never break on a dead detector, and
  the loop's degradation action (re-pause the recorder) is the only
  correct response. Do not unify the two patterns; they sit on
  opposite sides of the "who can fail safely" line.
- `interrupt.detect` carries a `streak` field (after-poll count,
  1..3) — beyond the spec's four trace fields, adopted from the Fish
  survey's rule/trigger telemetry. PH5's panel renders it; the
  acceptance walkthrough uses it to see WHY a trigger fired (3
  climbing windows vs one spike + two resets).
- Callbacks may be sync or async (`_maybe_await`) — the loop's
  interrupt action is async (epoch + stop + await cancel); tests and
  future callers can pass plain functions.

### PH4TSK3 — loop wiring

- **THE CancelledError trap (load-bearing)**: an interrupt driven from
  the detector's callback would cancel the turn task the loop is
  awaiting; the loop's `await turn_task` then raises CancelledError,
  which `except Exception` does NOT catch — it would propagate past
  every handler and kill the conversation loop on the first
  interrupt. The fix is `_race_interrupt`: the loop races turn work
  against the interrupt event and settles sequentially (bump epoch ->
  tts.stop -> cancel within the ceiling -> route). ANY future loop
  work that cancels a task it is itself awaiting must go through the
  same pattern (or await via cancel_turn_task before re-awaiting).
- Turn-end settlement is ONE idempotent helper at the top of the
  loop iteration (normal/interrupt/degrade/error all funnel there) —
  do not add per-path cleanups; a missed path is a monitor-mode leak
  into LISTENING (turns stop being detected).
- The epoch is bumped once per turn at turn start (all paths). The
  streaming branch's own bump was REMOVED — flag-off streaming turns
  now get their epoch from the shared bump; behavior identical.
- Non-streaming interrupted turns keep full-raw history (spec's
  transcript fidelity is the streaming consumer's path — PH4TSK4).
- Reactions during playback are harvested-and-DISCARDED at cleanup
  (v1-silent, spec future-consideration): the clip exists, is
  speech-trimmed, and is deleted without transcription. Stage 3 has a
  ready seam here.

### PH4TSK4 — transcript fidelity

- **`interrupted = not is_active()` at the consumer's exit is a
  CONTRACT with the loop's interrupt sequence**: the epoch is bumped
  BEFORE tts.stop() and cancel, so whichever face the cancellation
  takes (CancelledError, the stop flag, or a stale-epoch check), the
  finally's is_active() is False. If any future caller stops TTS
  without bumping the epoch, the transcript will keep full-raw
  semantics for that turn — detectable, not silent corruption, but
  worth a trace correlation in PH5.
- `turn.remainder` carries the full raw response (not the unheard
  suffix): chunk boundaries do not map to delta boundaries and
  cleaning changes text; the chat.chunk trace events already record
  what was heard, so trace + transcript together are unambiguous.
- An interrupt before first audio yields an EMPTY assistant entry —
  history roles are assigned by index parity (`user if i % 2 == 0`),
  so omitting the entry would flip every later turn's roles. The
  empty entry is the parity-preserving representation of "Bella
  said nothing".

## PH4 phase exit (2026-12-17)

All four tasks complete; 290 tests green offline (39 added this
phase: monitor recorder 13, detector 10, loop wiring 11, transcript
fidelity 5). Flag OFF is the measurement baseline throughout. The
live criteria (real interrupt latency, reaction behavior, no tail
audio in the room, degradation with the endpoint actually stopped)
are PH5's; the offline seams pin everything PH5 will observe.

### PH5 (live session 1, 2026-12-17 — trigger retuned 3 -> 2 consecutive)

- **Consec-3 missed 3/3 LIVE interrupt attempts.** The trace shows
  each attempt scoring p 0.92-0.97 on two consecutive windows, then a
  low window resetting the streak — the natural interrupt is SHORT
  ("wait, stop") followed by SILENCE while waiting for Bella to stop;
  that silence window reads as no-intent and kills the streak. The
  corpus never exposed this: scripted interrupt takes spoke a FULL
  utterance with a quiet tail, so 3 highs occurred inside the speech.
  CONSECUTIVE_WINDOWS: 3 -> 2 in interrupt_detector.py (docstring
  records the live evidence).
- **Corpus recomputation (cached decisions, p >= 0.6)**: interrupts
  7/7 at consec-2 (6/7 at 3); reaction takes that fire at 3 fire
  identically at 2 (their max streaks are 3-5) — ZERO marginal
  reaction cost for the +1 interrupt coverage. Silent controls 0/5
  at every setting.
- **REPORT DISCREPANCY (PH5 must resolve)**: spike-c-evaluation.md
  claims 2/9 reaction false-fires at consec-3 (reaction_001,
  reaction_006), but no threshold/gating on the CACHED decisions
  reproduces it — the cache says 7/9 takes fire at BOTH consec-2 and
  -3 (0.6-0.9 thresholds scanned; vad-gating tried). The deep-dive's
  exact method is not reproducible from the report. Consequence:
  the reaction protection must come from the question (most reaction
  windows score low) plus SHORT reaction durations, not the streak
  count — the live reaction test in the next session is the real
  measurement. If natural single reactions ("aah funny", ~1 s) false-
  fire at consec-2, the levers are threshold up or a 2-high + grace
  rule; measure before touching.
- Everything else in session 1 worked end-to-end: monitor mode live
  through 4 turns, 55 detector polls, EOU commits 0.43-0.46 s, and
  the two interrupt.clip events confirm the harvest path ran (the
  attempts' speech was captured, trimmed, and correctly DISCARDED at
  cleanup — only the trigger never fired).
- Post-shutdown "Event loop is closed" tracebacks in the log are
  cosmetic pipe-cleanup noise at exit (pre-existing; not this
  feature).

### PH5 (live session 2, 2026-12-17 — interrupt FIRED; action crashed on a sync stop)

- **The consec-2 retune is CONFIRMED LIVE**: the user's interrupt
  scored p 0.9707 / 0.8777 on consecutive windows and
  `interrupt.commit` fired — the trigger, streak, and trace pipeline
  all work. The session died in the ACTION: `await tts_engine.stop()`
  — `RemoteTTS.stop()` is a plain SYNC method (remote_tts.py:470;
  the streaming recipe always said `tts_engine.stop()` bare), so the
  await raised "object NoneType can't be used in 'await' expression",
  which the loop's `except Exception` caught and treated as fatal
  (break -> exit). All three call sites fixed to a bare call;
  the test fakes' `stop` made sync to match the real engine — the
  fakes had GUESSED async, which is why 290 offline tests never saw
  it. LESSON: fakes must mirror the real collaborator's signature,
  and the live session is the signature check that matters.

### PH5 (live session 3, 2026-12-17 — stale is_stopped muted every post-interrupt turn)

- **The interrupt, stop, harvest, and routing ALL worked live**
  (p 0.98/0.81 -> interrupt.commit -> interrupt.clip 1.47 s ->
  STT "No, actually." -> turn.heard -> THINKING). The defect was
  AFTER: every subsequent turn arrived at first_token and then died
  130-200 ms later with NO SPEAKING marker and zero chunks —
  `stream.complete complete=False`, silently. Bella consumed the
  user's words and said nothing for the rest of the session.
- **Root cause**: `tts_engine.stop()` sets `is_stopped=True`;
  `generate_speech` resets it only at ITS start, but the streaming
  consumer checks the flag BEFORE each chunk handover — so a stale
  flag from a previous turn's interrupt declines every chunk of the
  next turn without ever reaching the reset. Before barge-in nothing
  called stop() mid-conversation, so the stale-flag path never
  existed. The consumer now resets the flag at its START (a new turn
  is fresh by construction; a stop DURING the turn re-sets it and
  the per-chunk checks still see it live).
- Regression test: `TestStaleStopFlag` — interrupt a turn, leave the
  flag set, start a second turn on the same engine, assert it SPEAKS.
- **Session-1/2/3 pattern worth keeping**: the live sessions caught
  three defects no offline test saw (consec-3 unsuitable for natural
  interrupts; sync-vs-async stop; stale-flag muting) — each in ONE
  live turn. The offline suite pins semantics; the user's first
  minute on the mic is the real integration test. PH5's remaining
  live items: reactions-at-consec-2, interrupt+digression+"continue",
  degradation with the endpoint stopped.

### PH5 (live session 4, 2026-12-17 — harvest-at-trigger split interrupting utterances mid-sentence)

- **Session 3's fix held**: post-interrupt turns speak; every turn of
  the session answered. New defect found one layer deeper.
- **What happened**: the trigger fired ~1.5 s after speech onset —
  correct, that is the budget — but the ACTION harvested the clip
  while the user was still speaking. "Could you tell me a short story
  about a cat" became two turns: STT read "Um, listen. Could you tell
  me a short." (Bella answered the fragment), the continuation fired a
  SECOND interrupt ("Tory about a cat" — cut mid-word), answered
  separately. One utterance, two fragment turns, two answers.
- **Fix — promote, not harvest**: `promote_monitor_to_recording()` on
  the recorder: exit monitor mode INTO the recording state, seed the
  monitored speech as the in-progress turn, arm the silence clock from
  the last voice frame. The stop action is unchanged (epoch bump ->
  tts.stop -> cancel, all fast); the ROUTING now waits for the user to
  actually finish, decided by the same EOU path as every other turn —
  thinking-pause holds, fast commits, 5 s force ceiling. The bespoke
  `pending_input` routing path is DELETED (aligns with the standing
  direction: the branch is the revert; old seams that complicate go).
  The loop's promoted turn skips `resume_session()` (it would
  stop+reset+wipe the live turn) and polls `start_session()` directly.
- **Also measured live (kept for the record)**: natural laughs during
  playback peaked p 0.82-0.98 as single windows but never 2
  consecutive — consec-2 protected every reaction in the session (the
  PH5 live reaction item has its first data point). Gappy interrupt
  speech (pauses between phrases) resets the streak: one interrupt
  took ~4.7 s to fire — the same strictness that protects reactions;
  recorded cost, not a defect. A post-story laugh was EOU-committed
  as a real turn (she answered it) — reaction-awareness is recorded
  stage-3 future work. Monitor buffer bound 5 s -> 8 s: live interrupt
  clips measured 2.5-4.4 s with speech still ongoing at harvest.
- **Session pattern, four for four**: each live session caught one
  defect the offline suite could not see. This one (mid-utterance
  harvest) was a design-time semantic error, not a coding bug — the
  trigger marks "the user wants the turn", not "the utterance is
  complete". Promote encodes that distinction.

### PH5 (live session 5, 2026-12-17 — consec-2 missed SHORT interrupt bursts; confident-follower path added)

- **The promote fix held**: both interrupts that fired routed the FULL
  utterance ("Can you tell me a short story? Maybe about I don't know."
  taken whole, committed by EOU 1.5 s later). Session 4's fragment
  splitting is gone.
- **New failure**: four short interrupt attempts during the cat story
  each produced exactly ONE high window (p 0.90/0.67/0.64/0.90) with a
  low or borderline window between (0.43, 0.52 — just under the 0.6
  bar) — consec-2 never formed, she never stopped. Sustained speech
  still fired (p 0.85/0.74 back-to-back earlier in the same session).
- **Offline analysis before touching the trigger** (from the PH2
  window cache + live traces):
  - Burst durations overlap: corpus reactions 0.3-1.59 s, corpus
    interrupt mains 1.47-2.97 s — no duration cut separates them.
  - EVERY grammar variant (consec 2-3, grace-1, N-high-within-Ms,
    thresholds 0.45-0.7) fires 7-9/9 corpus reaction takes — the dense
    scripted reaction class cannot adjudicate; live sparse laughs are
    the only real reaction evidence.
  - Follower-window distributions on the corpus overlap completely.
  - The live sequences DO separate: interrupt bursts read confident
    (>=0.8) then borderline tails (0.43); live laughs read confident
    then LOW tails (0.23/0.37/0.09 — session 4, verbatim).
- **Fix — confident-follower OR-path** (measured, not guessed):
  a window p >= 0.8 whose IMMEDIATE next decision clears p >= 0.4
  fires, at the same latency class as consec-2. Validated: session-5
  attempts fire at ~1.0 s from burst onset; session-4 gappy interrupt
  fires ~1.7 s earlier; every recorded live laugh sequence stays
  protected; corpus marginal cost = reaction_005 only ("amused",
  1.59 s burst — same dense-scripted cost class that already fires at
  consec-2); corpus interrupt/silent costs unchanged. `interrupt.commit`
  now traces `trigger: streak | confident-follower` for live tuning.
- **Honest caveat recorded**: a laugh whose tail window reads >= 0.4
  right after a >= 0.8 window would false-fire — one live session of
  laugh data says tails read 0.09-0.37, but that is 3 samples. The
  live reaction item stays open through acceptance.

### PH5 (live session 6, 2026-12-17 — storyteller attribution flip after a cut-off story)

- **Session finding**: after the pirate story was interrupted mid-flow
  and the user said "I love that.", Bella replied "Spill the beans!
  What happens next in this tale..." — inviting the USER to continue
  the story SHE was telling. The user experienced it as her thinking
  the story was theirs.
- **Transcript verified sound**: history parity is structural (the
  consumer appends exactly user+assistant in `finally`), roles correct,
  every entry heard-only. NOT an infrastructure defect.
- **Why the model flipped**: its own last entry was a 10-chunk story
  cut mid-paragraph with no marker of why, and the user had been
  directing the story's subject twice ("make it about a cat" ->
  "make it about a pirate"). A 2B model resolves that discourse as
  user-owned narration and hands the thread back.
- **Spec assumption challenged**: "small models read cut-off dialogue
  natively" held for banter (sessions 1-5); a cut-off LONG-FORM STORY
  loses the attribution thread. Recorded cost; candidate mitigation
  is a single persona line (storyteller ownership — never ask the
  user to continue your own story). Persona is user-owned: decision
  pending.

### PH5 (live session 7, 2026-12-17 — reaction protection HELD live; the short-burst floor is measured and final)

- **Live reaction data point (the open PH5 item)**: the user's natural
  reactions during a 42 s story (p 0.65-0.68 singles) did NOT stop
  her — first live confirmation that the trigger grammar protects
  natural reactions. User confirms these were reactions.
- **The residual miss**: a very short real interrupt burst ("hey,
  stop"-class, ~0.5 s) reads one confident window (p 0.95) with a
  SILENT follower (0.048) — under both fire paths. Measured exhaustively
  before accepting: three question variants (turn-seeking control,
  "laughing or reacting", "Is the speaker laughing?") queried live on
  the corpus. Findings:
  - "Is the speaker laughing?" separates LAUGHS cleanly (laugh takes
    0.91-1.00 vs interrupt bursts 0.02-0.54) — but word-reactions
    ("aah funny", "mm-hm") correctly read not-laughing, so a
    laugh-gated single-window path still fires 9/9 reaction takes.
  - Silent takes contain confident windows over story bleed (9
    windows, QC >= 0.8 with nobody speaking) — all read VAD
    speech=False (a VAD gate would suppress them), but they prove
    ANY single-window fire path is unsafe; the streak/follower
    grammar is load-bearing protection, not just reaction tuning.
- **Design floor, recorded as final**: barge-in needs ~>= 1 s of
  speech. Shorter bursts are observationally identical to word
  reactions at 1.0 s windows (this is a property of the observable,
  not a tuning gap). User-facing consequence: to stop Bella, speak a
  full phrase ("hold on a second"), not one word. The spec's failure
  asymmetry stands: a false interrupt kills an enjoyed story (killer
  failure); a missed short burst is recoverable by speaking longer.
- **Persona decision (user)**: the storyteller-attribution flip
  (3 occurrences) is left as a recorded known cost — no persona line.
- EOU note: "Hey." + 4.8 s silence committed via eou query (p 0.53
  over threshold, just under the 5 s force ceiling) — the ceiling
  bounds real hesitations as designed.

### PH5 (live session 8, 2026-12-17 — Case C rerun: first reaction false-fire; confident-follower path removed)

- The interrupt.discard instrumentation (run 4's fix) paid off
  immediately: every monitored playback utterance now lands in the
  trace with its words, making reaction-vs-attempt classification
  factual instead of remembered.
- **Sympathy held**: "Oh, that's sad." -> single high window
  (p 0.89), no fire, discard traced. The live reaction ledger now
  covers laughs, sympathy, amused words, sparse singles — ALL held
  under the streak grammar.
- **The amused reaction FALSE-FIRED via confident-follower**
  (p 0.92 + tail >= 0.4): the story stopped mid-flow and the
  reaction was routed as a turn (STT garble "More bad hits heard."),
  which she then answered with confusion. The exact cost predicted
  when the path was added; live sample found.
- **The live ledger decided the removal** (user confirmed): no live
  stop EVER depended on the follower path — every working stop
  across sessions 3-8 fired via streak (or would have, one poll
  earlier). Its only live effect in eight sessions was this false
  stop. Per the spec's failure asymmetry (false interrupt = killer,
  missed soft burst = recoverable, and firm bursts fire in ~1 s via
  streak — Case B proved it), the path was removed. Trigger is
  streak-only again: p >= 0.6, 2 consecutive, window 1.0 s.

### PH5 (live session 9 / scripted test 2, 2026-12-17 — VAD-miss dropped a fired interrupt's utterance)

- **The defect chain**: the stop line fired the detector (Jev p
  0.81/0.60 on the rolling windows) but webrtcvad flagged none of its
  frames as speech — promote's guard (no speech boundaries -> nothing
  to promote) returned False silently, the interrupting utterance was
  DROPPED, and the loop took the plain-resume path. She stopped; the
  user's words vanished; their next real line ("Gone.") started a
  fresh turn 5 s later. The detector and the boundary-tracker can
  DISAGREE, and the disagreement ate the turn.
- **Fix**: promote is always called right AFTER a detector fire — the
  fire is itself evidence of speech. When VAD boundaries are missing,
  promote now salvages the last 2.5 s of the monitor buffer
  (boundaries=fallback in the interrupt.promote trace) and STT judges
  the audio: an empty transcription self-heals into a no-op turn.
  Returns False only when the recorder is dead or the buffer empty.
- Also from this run: take 1's "miss" was physical, not mechanical —
  a one-chunk joke completes in ~3 s; the scripted line cannot land in
  the last-sentence window. Test 2's script line needs a longer
  subject (a story, not a joke) for a true last-sentence window.

### PH5 (model-eval digression, 2026-12-17/18 — chat-model candidates, offline harness)

- **Why**: three live response-layer misses (story resumed after a
  stop; bare "Hold on." answered by launching the pending pirate
  story; "Hey, stop." read as criticism) are chat-model costs, not
  mechanism costs. The user downloaded three candidates and asked
  for an offline eval so live stop tests stop being confounded:
  Lexi-8B (Llama-3), Qwen3-8B, LFM2.5-8B-A1B (MoE), all Q4_K_M.
- **Harness**: `research/model-eval/run_model_eval.py` + `cases.json`
  — 4 exact live failure cases (pirate_after_cat, attribution,
  bare_hold_on, hey_stop) + 3 persona controls, 2 arms (persona /
  persona + interrupt-handling line), 3 samples each, app-exact
  prompt construction, streaming TTFT, keyword auto-verdicts; human
  review digest in `results/review.md`.
- **Harness parity fixes found by comparing against the app**: (1) the
  app sends `reasoning_effort: "none"` — the harness initially
  didn't and measured the baseline's THINKING phase (TTFT ~2 s vs
  the app's 33 ms). Fixed; all TTFTs now 10-20 ms. (2) Gemma's
  persona+line arm got WORSE with reasoning off (attribution 1/3,
  bare_hold_on 1/3) — the suppressed thinking was silently doing
  instruction-following work.
- **LFM2.5-8B is a hybrid reasoner that ignores `reasoning_effort:
  "none"`**: it streams a reasoning phase (median ~0.9 s dead air)
  regardless. Suppressed only via llama-server `--reasoning-budget 0`
  (added to its swap config entry). Two caveats found: the
  suppression leaks a bare `</think/>` tag into visible content
  (TTS would speak it — harness clean() now strips it), and it
  leaks internal planning into visible text on some gens
  (attribution s1: "So my response should be in line with Bella's
  personality..." spoken as the reply). Also its config path had a
  dot where the filename has a hyphen (Uncensored.Q4 vs
  Uncensored-Q4) — upstream 500, fixed.
- **Results (pass/3 per case, persona+line arm)**:

  | model | pirate_after_cat | attribution | bare_hold_on | hey_stop | ttft-med |
  |---|---|---|---|---|---|
  | Gemma-4-E2B (baseline) | 0/3 | 1/3 | 1/3 | 3/3 | 18 ms |
  | Lexi-8B | 0/3 | 3/3 | 1/3 | 3/3 | 11 ms |
  | Qwen3-8B | 0/3 | 3/3 | 3/3 | 3/3 | 13 ms |
  | LFM2.5-8B | 0/3 | 3/3 | 3/3 | 3/3 | 15 ms |

  VRAM while loaded (nvidia-smi): LFM2.5 5.3 GiB — every 8B Q4_K_M
  fits the ~7 GiB chat ceiling co-resident with the quartet.
- **Read**: pirate_after_cat fails on ALL models (the cat blend is a
  prompt-level or larger-model problem, not a model-class problem);
  the interrupt-relevant cases split the field: Qwen3-8B and
  LFM2.5-8B are the only ones fully green with the interrupt line,
  and Qwen3-8B is green WITHOUT it needing LFM2's server-side
  reasoning-budget flag and text leaks. Qwen3's cost: 1/18 control
  gens with ai-speak keywords (review.md has the text).
- **Decision is the user's** (persona feel matters); the mechanical
  ranking is Qwen3-8B > LFM2.5-8B > Lexi-8B ~ Gemma.

### PH5 (evaluation framework, 2026-12-18 — model-eval promoted to a root-level harness)

- Per the user's call, the model-eval digression tooling became a
  reusable, type-aware harness at repo root: `evaluation/run_eval.py`
  with `--type` (llm today; tts/stt/decision later, one subpackage
  each) and `--suite` (technical | behavioral | all). The old
  `tasks/.../research/model-eval` harness is marked SUPERSEDED in its
  docstring and kept as the session record.
- Technical suite (new): cold boot (request->first token with the
  child SIGTERM'd first via llama-swap /running + ss; no /unload in
  this swap version), warm TTFT, decode tok/s, and per-child VRAM.
  Measured: Gemma 2.3 s / 150 tps / 2.7 GiB; Lexi 1.4 s / 113 tps /
  5.8 GiB; LFM2.5 2.5 s / 338 tps / 5.3 GiB; Qwen3 1.5 s / 109 tps /
  6.0 GiB (all ctx 8192, same as the live chat slot).
- **Co-residency flag for the model decision**: Qwen3-8B measured
  5966 MiB solo (incl. ~0.4 GiB CUDA context); the quartet leaves
  ~5.5 GiB free on the 16 GiB card — Qwen3 is MARGINAL for the live
  chat slot and needs a co-residency check before any switch; LFM2.5
  (5.3 GiB solo) fits more comfortably but carries its reasoning
  leaks (previous entry).
- Behavioral suite ported unchanged but marked PROVISIONAL in the
  module docstring and results: the keyword verdicts are known-fragile
  and the case set rethink is tracked work (user decision pending).

### PH5 (behavioral eval design + prompts.yaml keyed units, 2026-12-18)

- The evaluation design generalized (user-driven): the persona prompt
  decomposes into CATEGORIES (identity / qualities / rules /
  behaviors / judgment + boundaries, self_knowledge defined-empty for
  future prompts) x UNITS (one prompt bullet, the judgeable
  granularity). Tests declare probed unit ids; the judge — human
  first, Jev later over TTS — answers ONE generic question per unit:
  "A speaker was told: <unit>. Does their reply follow it?" Result
  shape: compliance matrix (test x unit) rolled up per category. No
  hand-crafted feature questions, no auto-verdicts; Jev's round is
  scored against the human ground truth.
- **prompts.yaml restructured into keyed units + assembly layout**
  (kills the drift problem): PromptConfig.get_system_prompt()
  assembles from units; PromptConfig.get_unit(id) exposes instruction
  texts to the evaluation harness — one source of truth for what the
  model hears and what it is judged against. Byte-pinned by a golden
  test (test_prompt_config.py) written and verified against the OLD
  blob first, then the restructure proved byte-identical (302 passed).
  chat_manager untouched (same interface).
- behavioral_cases.yaml v4 (DRAFT, not runnable yet): 14 tests,
  probes audited so every unit is probed by >= 2 tests; audit added
  authentic to compliment_with_edge (apologizing-for-personality
  trap), self_deprecating_user (empty reassurance = forced
  positivity) and spoken_form to opinion_ask (pros/cons list trap),
  self_entity + spoken_form to casual_greeting ("how's it going" is
  the 'as an AI I have no state' trap).

### PH5 (behavioral process round-tripped with an agent evaluation, 2026-12-18)

- The evaluation became MULTI-EVALUATOR by design (user-driven): the
  agent (me) evaluated all 42 baseline replies (162 yes/no) as
  `answers_agent.json` — kept on the side, never touching the human
  sheet. `--collect` now rolls up every evaluator (human A: lines +
  any answers_<name>.json) and reports per-unit agreement between
  pairs; Jev's later answers land as `answers_jev.json` and get the
  same comparison against the human ground truth.
- Agent read of the Gemma baseline (full matrix in
  scores_agent.json): rules 46/51 and judgment 9/12 strong; behaviors
  28/36 and qualities 43/57 weak. Dominant failure: opinion
  questions get dodged or both-sides-hedged (think_for_yourself
  9/15, direct 10/15; 5 of 9 stance-probed samples dodge). Cross-
  cuts: every one of the 42 replies opens with "Oh" (register tic);
  two incoherent samples (absurd_claim s2 self-contradicts,
  self_deprecating s0 misreads who is being self-deprecating);
  markdown emphasis (*you*) leaked into a spoken reply; confidently
  false facts twice (marine-vs-insects, fish-vs-stars) with NO
  taxonomy unit to catch them — factual grounding is a candidate
  new category for a future prompt.
- Calibration notes live inside answers_agent.json so borderline
  calls (length strictness, verbal ordinals vs lists, conditional
  stances) are auditable and adjustable before the human round.

### PH5 (behavioral: --decision-model wired, 2026-12-18)

- behavioral runs now take `--decision-model true|false` (default
  false = generation + review sheet only, for external evaluation).
  true = after generating, every reply is rendered by the app's own
  TTS (BELLA_TTS_MODEL/VOICE, whole-file WAV), resampled to mono
  16 kHz, and Jev is asked each probed unit's judge question about
  the AUDIO — same question as the human sheet; p_true >= 0.5 = yes;
  probabilities stored in answers_jev.json for later calibration
  against the human ground truth. TTS/Jev failures are recorded per
  run, not fatal.
- Smoke (qwen3_8b, 1 sample): 54/54 decisions, 0 errors. First
  calibration signal (recorded, NOT analyzed yet per the process):
  Jev is strongly yes-biased (most p=1.00) EXCEPT register_shift,
  where all three units read 0.06-0.20 — worth checking once the
  human ground truth exists.

### PH5 (behavioral: --llm-assessment wired, 2026-12-18)

- Fourth evaluator path: `--llm-assessment true [--llm-assessor
  default|self|<id>]`. It reads the STORED replies.json only (bypasses
  other evaluators' answers, no regeneration), makes one JSON-mode
  judge call per reply (all probed units at once; never one call for
  everything), then one call per category for a written assessment
  and per-unit notes. Default assessor is DATA: `_default_assessor`
  in models.json (set to bella_eval_qwen3_8b); `self` = the model
  under test. Judge calls run at temperature 0.1 with
  reasoning_effort none, strict-JSON system prompt, one retry on
  unparseable output.
- Report integration: `assessment_<assessor>.json` flips the report's
  default assessment to "llm-assessed" (LLM-written category lines
  replace the static ones; PASS/FAIL chips stay score-driven) and
  adds a per-unit note column to the unit table.
- Smoke (Gemma assessing qwen3_8b's 14 stored replies): 54/54
  verdicts, 5 assessments, all parses clean. Recorded, not analyzed:
  the Gemma judge scored qwen3_8b 53/54 — judges appear lenient;
  calibration against the human ground truth remains the decider.

### PH5 (behavioral: judge notes vs Jev, 2026-12-18)

- The llm judge now SEES Jev: per reply, Jev's verdicts are included
  in the judge prompt; per category, Jev's unit scores ride along. The
  judge's JSON schema gained a `notes` field — short notes ONLY where
  the case is borderline/unclear or the judge disagrees with Jev (and
  why). Notes stay inside assessment_<assessor>.json as `reply_notes`;
  category assessments may mention divergence where it matters.
- Smoke (Gemma judging qwen3_8b with Jev's answers present): 54/54
  verdicts, 2 reasoned notes (borderline witty; a softening-vs-direct
  call), and on register_shift the text judge INDEPENDENTLY agreed
  with Jev's match_moment=no — first cross-evaluator convergence data
  point on the case where Jev read 0.06-0.20.

### PH5 (behavioral: full 3-model clean run, 2026-12-18)

- Results wiped to a fresh slate; the three candidates run end-to-end
  (3 samples each): generate -> Jev decisions (162/162 per model, 0
  errors) -> Qwen3-8B judge assessment (default assessor, data in
  models.json; qwen judged its own replies, marked self) -> reports.
- Overall scores (yes/162):
  - Lexi-8B: jev 151 (93%), qwen-judge 150 (93%) — EXCELLENT/EXCELLENT
  - Qwen3-8B: jev 144 (89%), qwen-judge 143 (88%) — GOOD/GOOD
  - LFM2.5-8B: jev 159 (98%), qwen-judge 154 (95%) — EXCELLENT/EXCELLENT
  - Recorded, not analyzed: both machine evaluators agree tightly per
    model (delta 1-5 answers); all scores cluster high — machine
    judges read lenient vs the agent's earlier baseline read of the
    same test set (Gemma 81%). Human ground truth remains the
    calibrator; unit-level differences live in the reports.

### PH5 (agreement bug fixed, 2026-12-18)

- collect()'s evaluator agreement was computed over the per-unit
  ROLLUPS after the refactor (compared one list element per unit —
  the "12/12" figures were meaningless). Fixed: agreement is now
  over the flat (test, sample, unit) answers — every individual
  answer must match. True qwen-judge vs jev agreement on the clean
  run: Lexi 161/162 (99%), Qwen3 161/162 (99%), LFM2.5 157/162 (97%).
  The two machine evaluators converge tightly; the deciding round
  remains the human ground truth.

### PH5 (staged evaluation redesign, 2026-12-18)

- `--decision-model` replaced by the staged design:
  - stage 1 `--first-stage none|jev|llm` — who answers the 162
    judge questions: none (results only), Jev over TTS audio, or
    the assessor LLM (`answers_<assessor>.json`).
  - stage 2 `--llm-assessment true` — the LLM's final evaluation
    OVER the first stage's answers ONLY (Jev's when present, else
    its own): per-reply review notes (unclear/borderline cases,
    disagreements with the stage-1 calls and why), a written
    per-category assessment and per-unit notes. Produces NO new
    verdicts; writes `assessment_<stage1>.json`, and the report
    shows it as "llm-assessed by <assessor>" plus a Judge notes
    section under the unit scores.
- Old both-evaluators artifacts (qwen answers/scores/report/
  assessment from the 3-model run) deleted — they were generated
  by the superseded design where qwen ran a full independent
  evaluation.
- Stage 2 run over Jev's answers for all 3 models (qwen3-8b
  default assessor): 126/126 review calls parsed, 0 errors.
  Observation recorded, not analyzed: the reviewer writes notes
  on almost every reply (39-41 of 42 per model) — it flags rather
  than filters; may warrant a stricter note prompt later.
- report()/collect() now honor `--model` (previously ignored —
  they always processed every stored model).
- README flag table and evaluator section updated to the staged
  flow.

### PH5 (plain result names + human_result folder, 2026-12-18)

- Per-model behavioral results use plain file names now — who
  produced what lives in the file contents (`first_stage`,
  `evaluator`, `assessor` fields): `answers.json` (stage 1),
  `assessment.json` (stage 2), `scores.json`, alongside
  `replies.json` and `review.md`. The suffixed files were migrated
  and the old in-dir `report_jev.html` removed.
- Human-readable reports no longer land in the model dirs: they go
  to `evaluation/human_result/`, named `<suite>_<model>_<method>.html`
  — method is the first stage (`jev`/`llm`) plus `-llm` when an llm
  assessment was made over it; the human sheet would be `_human`.
  Current set: `behavioral_{lexi,qwen3,lfm2}_{jev-llm}.html`
  (regenerated, verified: assessor label + Judge notes present).
- `answers.json` answers get a `first_stage` field at write time so
  the method is derivable without filename conventions; collect()
  now writes one `scores.json` per model (machine evaluator; the
  human ground truth stays in review.md).

### PH5 (technical report wired into human_result, 2026-12-18)

- The technical suite gets the same human-readable treatment:
  `--report` now dispatches per suite (any suite module exposing
  report()/collect()), and technical.py renders its STORED results —
  no rerun — into `evaluation/human_result/technical.html`: one
  comparison table over all measured models (params, cold boot,
  ttft median/max, decode tok/s, vram with a bar vs total GPU) plus
  a what-is-measured legend. One page, not per model: technical
  facts are comparative.
- Shared report style extracted to `evaluation/llm/report_style.py`
  (REPORT_CSS + bar + human_dir); behavioral.py now imports it
  instead of defining its own copy (behavioral reports regenerated
  and verified unchanged).

### PH5 (mechanics suite v2: probes, human-like handling, 2026-12-18)

- Per the user's refinement notes: persona controls dropped from
  mechanics (behavioral covers persona compliance); the case set
  rebuilt around PROBES — per-case yes/no judge questions instead
  of one criterion. Handling cases (stops, switches, resumes,
  reactions, reformations) carry a `human_like` probe next to the
  functional one: the handling must feel like something a person
  would do, not just be correct.
- Transitions judged softly: a brief transitional nod to the old
  subject (e.g. one cat remark before the dog story) is fine and
  even human — what matters is that the transition eventually
  happens. self_correction reworked accordingly; pirate_after_cat
  still fails a genuine cat-pirate BLEND but passes a clean switch.
- New `complex` group (layered exchanges): stacked_changes (double
  reformation — the LAST request must win), recall_after_detour
  (recall across a full topic detour), interrupt_then_redirect
  (stop + redirect packed in one turn).
- Full staged judging wired: --first-stage none|jev|llm,
  --llm-assessment (review notes per probe + per-group assessment),
  collect scores.json (by arm / probe / case / group), report to
  human_result/mechanics_<model>_<method>.html with both arms per
  case. --llm-assessment dispatch in run_eval is per-suite now.
- LFM2.5-8B dropped from the tested registry per the user's call
  (results kept on disk). Superseded 1-sample Gemma smoke removed.

### PH5 (batched evaluator + app-parity fixes, 2026-12-18)

- The evaluator LLM no longer gets whole replies at a time: both
  stages are batched around ONE selected group per call. Behavioral:
  one call per test (all samples + probed units, organized
  sample-by-sample). Mechanics: one call per case x arm. The
  harness collects; ONE final call per model writes the overall
  assessment only -- per-category/group lines in the reports are
  the deterministic rule-based ones now (llm category text and
  unit notes dropped with the old per-reply loop).
- assessment.json format: {assessor, evaluator, model, overall,
  reply_notes} -- overall paragraph + per-item review notes from
  the batched calls.
- App-parity bugs found in mechanics while the user reviewed the
  Gemma replies (the run was stopped): the app appends the current
  input to history only AFTER the turn, but hey_stop and
  stacked_changes duplicated their input as the last history entry
  (fixed); the app sends max_tokens=None (model decides), the
  harness capped 700 and truncated stories mid-sentence (cap
  removed). Behavioral keeps its 700 cap for now -- its replies
  are short and the 3-model results were generated with it; noted
  as a possible parity follow-up.

### PH5 (assessment shape restored, batched production, 2026-12-18)

- The user rejected the {overall, reply_notes} assessment shape --
  assessment.json keeps its ORIGINAL form: {assessor, evaluator,
  model, assessment (per category), unit_notes, reply_notes}.
  What changed is only HOW it is produced:
  - batched review: ONE call per unit -- every run probing that
    instruction together, producing that unit's note and its reply
    notes (12 calls per behavioral model; mechanics: one call per
    case x arm for the reply notes);
  - ONE final call takes the collected scores + unit notes and
    writes the per-category / per-group assessment.
- Behavioral stage-2 rerun for all 3 models with this flow (12
  batch calls + 1 final each); report rendering restored to the
  llm-assessed category lines + unit-note column.
- Behavioral reply-note density dropped with batching (15-24 per
  model vs 39-41 in the per-reply design) -- the batched reviewer
  flags fewer items; recorded, not analyzed.

### PH5 (mechanics jev stage chunked + bounded, 2026-12-18)

- The whole-reply-at-once jev stage was the hang the user spotted:
  one giant TTS render per reply (2396-char story stuck 15+ min;
  a 46-char test sentence took 14 s) plus the full audio in every
  decide() call -- far outside Jev's live-utterance regime.
- Now: replies are TTS-rendered in sentence chunks (~250 chars;
  ~4 s per chunk render vs minutes for the single giant request)
  and every probe question is asked per chunk over a bounded
  PREFIX of the audio (first ~45 s), mean p_true -> yes/no.
  Per-chunk probabilities recorded in answers.json for
  calibration. The full uncapped reply text stays in
  replies.json / review.md for the human and llm evaluator.
- Validated against the stored Gemma replies before relaunching:
  12 chunks from the 2396-char reply, jev decide 0.0 s per chunk.

### PH5 (one decision per call + no-story cases, 2026-12-18)

- Stage-1 judging is now strictly one decision per call, jev and
  llm alike. Jev hears ONE small piece of audio per decision --
  the reply's first sentence-chunk of TTS (~250 chars, ~15 s),
  its live-utterance regime -- no chunk bundles, no mean
  aggregation. LLM stage-1 verdicts (both suites) went back to
  one call per question: one reply, one instruction/probe, one
  JSON verdict. Stage-2 batched review/assessment calls (the
  approved batches) are unchanged.
- The real fix for the wall-of-text problem was upstream: the
  mechanics cases asked for STORIES, which made the model write
  walls of text, TTS render them, and the evaluators judge them.
  mechanics_cases.json rewritten under a NO-STORY RULE: all
  established content is fun facts, jokes, one-liners, so a
  compliant reply is 1-3 sentences. Trace-faithful parts kept
  (garbled inputs, exact stop words, mid-generation cutoffs);
  react_during_story -> react_during_reply, resume_story ->
  resume_reply (content no longer a story).
- Gemma-4-E2B rerun on the new cases: replies 39/172/654 chars
  min/median/max (was up to 4.6k), nearly all replies one TTS
  chunk, 150 jev answers 0 errors. Score 127/150 (85%) GOOD.
  Recorded, not analyzed: the persona+line arm scored WORSE than
  plain persona (60/75 vs 67/75; stops 5/9 vs 9/9, switches 0/3
  vs 2/3) -- the interrupt line hurts Gemma more than it helps.
  lexi8b/qwen3_8b not yet rerun on the new cases.

### PH5 (behavioral verified per-decision; Gemma behavioral + lexi mechanics, 2026-12-18)

- Behavioral audited for the one-decision-per-call rule: jev gets
  only that reply's audio with one unit question per decide();
  llm stage-1 is one call per (reply, unit). Behavioral replies
  are short by design (persona instruction caps length), so each
  jev call is already in the live-utterance regime. Dead batched
  _test_review_messages removed. No re-runs needed for the
  already-scored behavioral models.
- Gemma-4-E2B behavioral run (verification): 162 jev answers 0
  errors, 143/162 (88%) GOOD; replies 44/159/770 chars.
- bella_eval_lexi8b mechanics on the no-story cases: 150 answers
  0 errors, 121/150 (81%) GOOD; replies 41/253/1101 chars.
  Recorded, not analyzed: switches 1/3 on BOTH arms -- the
  cat-to-pirate fact switch is lexi's weakest mechanic.

### PH5 (qwen3_8b mechanics on the no-story cases, 2026-12-18)

- bella_eval_qwen3_8b mechanics: 150 jev answers 0 errors,
  120/150 (80%) GOOD; replies 16/367 chars median, but qwen
  LOOPS on the joke cases: attribution and interrupt_then_redirect
  produced 27k-29k char walls retelling the same joke endlessly
  despite the short asks. Recorded, not analyzed. Jev still heard
  only the first sentence-chunk, so the eval stages stayed fast.
- Recorded, not analyzed: the arms flipped vs Gemma -- qwen's
  persona+line arm scored BETTER than plain persona (64/75 vs
  56/75; stops 8/9 vs 3/9), the interrupt line helps qwen where it
  hurt Gemma. switches 1/3 on both arms, same weak spot as lexi.

### PH5 (judge-call robustness fix, 2026-12-18)

- qwen's stage-2 crashed on the first run: its 29k-char looping
  walls (attribution, interrupt_then_redirect) embedded in the
  batched group-review prompts blew the assessor context
  (llama-swap 400) and the unhandled exception killed the whole
  stage. Two fixes: replies are clipped to 4000 chars in every
  judge prompt (_clip_reply, same spirit as jev hearing only the
  first chunk), and _judge_json_call returns None on HTTP errors
  so one failed group call can no longer kill the stage.
- qwen stage-2 rerun over the stored answers: assessment written
  for all 3 groups, 25 reply notes; report regenerated with the
  jev-llm suffix. Final: 120/150 (80%) GOOD.

### PH5 (technical e2e response time, 2026-12-18)

- The technical report showed TTFT and decode speed but never the
  end-to-end wait the user asked about (prompt in -> full response
  delivered). Added two metrics, captured in the existing probes:
  e2e_short_s (request -> last token of a ~32-token reply, the
  full wait for a typical Bella-length response, median/max) and
  e2e_256_s (request -> last token of the 256-token generation).
  Report table gained 'short reply' and 'long reply' columns.
- Technical suite rerun for the 3 current models (--cold, 5
  samples): short reply ~0.23s Gemma / ~0.29s lexi / ~0.30s qwen;
  long reply 1.76s / 2.31s / 2.24s; ttft 13-17 ms all three; boot
  3.0s / 2.5s / 2.5s. lfm2_8b stored results keep the old shape
  (new columns show a dash). Recorded, not analyzed.

### PH5 (model ids renamed, 2026-12-18)

- The temp bella_eval_ ids are gone: llama-swap now serves Lexi_8B,
  Qwen3_8B, LFM2_8B (config renamed + llama-swap restarted,
  verified: /v1/models clean, live chat smoke on Qwen3_8B ok).
  models.json registry and _default_assessor follow; Bella/.env
  BELLA_CHAT_MODEL=Qwen3_8B (the app now runs qwen).
- Stored results and report HTMLs keep the old bella_eval_* dir
  names as history per the user's call; new runs write under the
  new ids.

### PH5 (decision_model suite moved into evaluation/, 2026-12-18)

- The Jev evaluation graduated from research spike to evaluation
  set: run_evaluation.py -> evaluation/llm/decision_model.py
  (suite interface: run(args) fresh corpus replay, report(args)
  deterministic HTML), corpus + results ->
  evaluation/llm/decision_model_corpus/ (labels/MANIFEST/summary
  committed, wavs + raw decisions still local-only, .gitignore
  moved with them). record_corpus.py retargeted to the new corpus
  dir. run_eval.py gained --suite decision_model (no chat-model
  axis: one run over the corpus; report hook works with --report).
  Standalone CLI keeps --self-test/--limit/--reuse/--full-windows.
- Verified: plumbing self-test OK under uv; report generated from
  the stored summary -> evaluation/human_result/decision_model.html
  (sweep + timer baseline, window accuracy, best triggers).
- The stored evaluation_summary.json numbers are unchanged — the
  live corpus replay was NOT rerun with this move.

### PH5 (decision_model promoted to its own TYPE, 2026-12-18)

- decision_model is no longer an llm suite: it is a TYPE
  (evaluation/decision_model/), per the run_eval contract one
  subpackage per slot. Layout now respects the conventions:
  corpus/ holds the clips (labels.json, MANIFEST.md, wavs
  local-only), results/ holds evaluation_results.json (local) +
  evaluation_summary.json (committed), the suite module is
  turn_taking.py, and models.json registers qwen_audio_jev for
  reference.
- run_eval.py: SUITES is per-type now (llm: technical/behavioral/
  mechanics; decision_model: turn_taking), and run_suite detects
  the model axis from the module's run() signature — run(args)
  runs once (no model axis), run(model, args) per registered
  model. The three suite-module loaders deduped into
  load_suite_module().
- Report regenerated via --type decision_model --suite turn_taking
  --report (report_style imported from the llm package — shared).
  Self-test green under uv. README documents the new type.

### PH5 (results renamed to the new model ids, 2026-12-18)

- The user renamed the stored result dirs from the temp
  bella_eval_* ids to the final ones (results/behavioral and
  results/mechanics: Lexi_8B, Qwen3_8B; Gemma-4-E2B unchanged),
  regenerated the report HTMLs under the new names, and updated
  the assessor field in Gemma's mechanics assessment to Qwen3_8B.
  The superseded research/model-eval spike (cases.json,
  run_model_eval.py, its results) is deleted — the evaluation/
  harness replaced it.

### PH5 (turn-taking defaults flipped ON, 2026-12-18)

- Live smoke found the features silently inert: BELLA_EOU and
  BELLA_BARGE_IN were unset and both defaulted OFF, so the app ran
  the classic loop (mic paused during playback, fixed 1.5 s timer,
  zero Jev events in the trace). Flags enabled in .env for the
  live session, then the DEFAULTS flipped in config.py per the
  user's call: both now ON when unset; "0"/"false"/"off"/"no"
  opts out (revert stays a config change). Docstrings, main.py
  comment, roadmap doc updated; 4 tests updated to the new
  default semantics (302 pass).
