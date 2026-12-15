# Plan: Turn-taking — Jev EOU + barge-in (roadmap priority 3)

Source of truth: `tasks/turn-taking/spec.md` (approved 2026-12-16).
Approach assessment `approach-assessment.md` [A] and route survey
`research/jev-http-route-survey.md` [J] carry the measured evidence.
All file paths verified against the current tree. The streaming
feature's seams are implemented and green; this plan consumes them.

## Final decisions (spec open questions, resolved here; numerics stay with Spike C)

1. **Evaluation harness location**: `tasks/turn-taking/research/harness/`
   — feature scaffolding with the correct lifecycle (dies with the
   folder; the report records the method well enough to rebuild).
   Corpus audio is NOT committed: recordings live in
   `tasks/turn-taking/research/corpus/` behind a `.gitignore`; a
   committed `corpus/MANIFEST.md` lists every file with its class
   (complete-turn / thinking-pause / playback-window / reaction) and
   ground-truth label.
2. **Module placement** (transport vs policy layering):
   - `Bella/src/inference/jev_client.py` — transport only (encode,
     POST, parse; same conventions as `remote_tts.py`).
   - `Bella/src/utility/turn_end_decider.py` — the EOU decider
     (question, threshold, ceiling, fallback policy) consumed by the
     recorder's hook.
   - `Bella/src/utility/interrupt_detector.py` — the barge-in polling
     detector; the loop wires it (recipe stays in `main.py` beside the
     streaming consumer).
3. **Question texts** (starting points; Spike C may retune):
   - EOU: "Has the speaker finished their current conversational turn?"
   - Plain VAD: "Is anyone speaking in this audio?"
   - Turn-seeking variant: "Is the speaker trying to interrupt and take
     the turn?" — measured against the reaction class; the better
     separator wins (spec, Spike C metrics).
4. **Flags**: `BELLA_EOU`, `BELLA_BARGE_IN` — accessors `eou()` /
   `barge_in()` in `src/inference/config.py`, truthy convention, default
   OFF during development; shipping defaults decided at PH5 acceptance.
5. **webrtcvad stays** the listening-path frame detector (spec
   non-goal); the subsumption question is recorded, not acted on.
6. **Transcript fidelity**: heard-only on interrupt is v1 scope (PH4),
   chunk granularity, no tags — spec's deliberate consequence note is
   the accepted trade.

## Phases

- [ ] **PH1 — Jev decision client** (spec piece 0)
  - `Bella/src/inference/jev_client.py`: `decide(audio, question,
    decision_type="noul", timeout=0.5) -> JevDecision(p_true, wall_ms)`;
    int16-mono-16k input (np array or bytes), WAV encode, raw base64
    (no data: URI), top-level `"model": "qwen_audio_jev"`, options
    values as STRINGS [J]; parse `answers[q1].noul`; per-call HTTP
    client closed per request; errors raise.
  - Accessors `eou()` / `barge_in()` in `Bella/src/inference/config.py`
    (default OFF), documented in the module docstring.
  - Mock route: `/v1/tasks/run` in `Bella/tests/inference/mock_endpoint.py`
    — controllable `p_true`, recorded request bodies (the chat-route
    pattern), including the 400-on-unknown-option trap [J].
  - Tests: wire format pinned (headers, base64 body, options strings,
    model key, response parse), error paths (unreachable, bad schema,
    timeout), client-per-call discipline.
  - Exit: client + accessors green offline; live smoke against the
    plane once (one real cls decision) to pin the wire for real.

- [ ] **PH2 — Spike C: real-audio evaluation** (spec piece 1; gates
  PH3's parameters and PH4's detector)
  - Harness in `tasks/turn-taking/research/harness/`: corpus runner
    (batch decisions over labeled windows), metrics (premature-cut
    rate, end-detection delay, balanced accuracy, reaction
    false-trigger rate), parameter sweep (threshold / interval /
    consecutive windows / window length), output tables for the
    report.
  - **Recording session — USER PARTICIPATES**: headset on, four
    classes per the spec corpus (complete turns; thinking-pauses;
    playback windows; reactions). WAVs into `corpus/` (gitignored),
    labels into `corpus/MANIFEST.md`.
  - Report: `research/spike-c-evaluation.md` — EOU-vs-timer numbers,
    stage-1 VAD balanced accuracy vs the ~90% bar, reaction-class
    results, discriminator question verdict, GO/NO-GO decisions:
    stage-1 detector model (Jev vs Silero), trigger parameters, EOU
    parameters (first-candidate delay, poll interval, threshold,
    max-wait ceiling).
  - Exit: report committed with every GO/NO-GO backed by data; PH3
    and PH4 task files are written against these numbers.

- [ ] **PH3 — Stage 2: EOU endpointing** (spec piece 2, flag `BELLA_EOU`)
  - Recorder hook in `Bella/src/utility/buffered_recorder.py`: optional
    `turn_end_decider`; candidate at ~0.4 s silence; async decision in
    the stream loop with a snapshot buffer tail (~8 s); commit ->
    today's stop path; flag OFF or no decider = byte-for-byte today.
  - `Bella/src/utility/turn_end_decider.py`: Jev-backed decider with
    PH2-tuned threshold + max-wait force-commit ceiling; fallback to
    the fixed timer on unreachable/timeout, traced.
  - Trace: `eou.query` (p_true, wall_ms, threshold), `turn.commit`
    (source: timer | eou | eou-force, silence_ms). Loop unchanged.
  - `warm_models` warms Jev when `eou()` is ON.
  - Tests: new `Bella/tests/utility/` test files with synthetic frames
    (no live audio): candidate policy, decider commit/hold, fallback
    on client failure, force-commit ceiling, flag-off byte-identity.
  - Exit: EOU turns commit on Jev decisions offline-tested; flag OFF
    identical to main; full suite green.

- [ ] **PH4 — Stage 1: barge-in** (spec piece 3, flag `BELLA_BARGE_IN`)
  - Recorder monitor mode: capturing with the turn pipeline suppressed,
    bounded rolling window; loop stops pausing at THINKING when the
    flag is ON.
  - `Bella/src/utility/interrupt_detector.py`: poll task from turn
    start to turn end; PH2-chosen discriminator question + trigger
    (threshold/consecutive windows); detector model per PH2 verdict
    (Jev or Silero contingency — if Silero, its integration is its
    own task inside this phase).
  - Loop wiring in `main.py`: detector task lifecycle, interrupt
    action = epoch + `tts_engine.stop()` + `cancel_turn_task` (the
    documented recipe), recorder restore + interrupting-utterance
    routing as the next turn.
  - Transcript fidelity: heard-only assistant entry on interrupted
    turns (chunk granularity, no tags); tracer keeps the unspoken
    remainder; flag OFF keeps raw-text semantics.
  - Degradation: endpoint failure mid-turn = barge-in off for that
    turn, traced; never blocks playback.
  - Trace: `interrupt.detect`, `interrupt.commit`.
  - Tests: monitor-mode recorder, detector trigger/hold with fake
    decisions, interrupt action against mock TTS/streaming seams (no
    double-speak, pending discarded, next turn routes the utterance),
    transcript fidelity on interrupt vs normal turn, flag matrix.
  - Exit: all interrupt seams testable-green offline; flag OFF
    identical to main.

- [ ] **PH5 — Live verification & acceptance**
  - Live sessions with the trace panel (`--panel`), both flags ON:
    normal turns (EOU commit sources visible), thinking-pause holds,
    interrupt + digression + "continue", reactions during playback.
  - Degradation live check: Jev endpoint stopped, both flags ON —
    full conversation on fallbacks, no hangs.
  - Walk the spec's acceptance checklist; record in the task's final
    brief + NOTES.md.
  - Decide shipping defaults with the user, from the live evidence.
  - Docs: `.env.example` + `Bella/README.md` flag rows;
    `doc/features/turn-taking.md` per the doc conventions
    (self-contained, workflow-agnostic, setup-agnostic).

## Good code practices

- Match the repo style: type-hinted async, module docstrings that
  explain the WHY, Google-style Args/Returns, constants at module top.
- Additive only: `buffered_recorder.py` gains a hook and monitor mode
  behind flags — the existing pause/stop/trim paths keep their shape;
  `main.py`'s flag-off branches untouched; streaming consumer extended
  only where the spec says (heard-only append on interrupt).
- No new dependencies; stdlib + httpx + numpy as already used (Silero,
  if the contingency wins, is its own task with its own dependency
  decision).
- Env flags only through `src/inference/config.py` accessors.
- Transport in `src/inference/`, policy in `src/utility/`, orchestration
  in `main.py` — the layering the repo already follows.
- Recorder is testable without audio hardware: synthetic frames and
  injected deciders/detectors; no live audio in the default suite.

## Good testing practices

- pytest + pytest-asyncio strict mode; extend existing files where one
  exists, new `Bella/tests/utility/` for recorder/decider/detector.
- Mock at the transport seam: the mock `/v1/tasks/run` route (PH1);
  no live endpoint in the default suite; live checks stay `-m live`.
- Flag tests via `monkeypatch.setenv` + accessor re-read; assert
  byte-for-byte today's behavior on flag OFF.
- Timing assertions stay loose (completion, not wall-clock ms);
  asyncio.wait_for with generous ceilings against hangs.
- Interrupt tests assert observable state: epoch advanced, queue
  drained, no double-speak, transcript heard-only, `stream.complete
  =false` by construction.
- Every task ends with the full suite green: `uv run pytest` from the
  repo root.

## Comments and hygiene

- Comments describe behavior and invariants, cite research in one
  line when non-obvious (e.g. "[J] options values arrive as strings").
- No commented-out code, no TODO stubs; discoveries go to
  `phases/NOTES.md`.
- No debug prints; use the modules' existing logger objects.
- Minimal diffs; each task leaves the tree green.

## Working agreement (process)

**One phase at a time.** Only the current phase has task files; a phase
is tasked only when the previous one is implemented and green — task
files are written against actual state. PH2's report is the actual state
PH3/PH4 task files must incorporate (parameters, detector verdict).

The agent executing a task reads exactly three documents:
1. **The plan** — phases, practices, where the task fits.
2. **The phase file** — the phase's task list in general, exit criteria.
3. **The task file** — the detailed directives.

Per task: one at a time, in phase-file order; before starting read
`phases/NOTES.md` (entries against this task + phase-level entries of
this and earlier phases); after finishing append a **final brief** to
the task file and file discoveries to NOTES.md (task-level for existing
tasks, phase-level for future phases).
