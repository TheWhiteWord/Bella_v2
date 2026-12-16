# PH4 — Stage 1: barge-in (flag `BELLA_BARGE_IN`)

Part of `tasks/turn-taking/plan.md` (PH4); spec design piece 3. This
file lists the phase's tasks in general — detailed directives live in
the task files under `task/`.

**Why now**: PH3 shipped EOU endpointing and proved it live. The
loop's remaining robotic behavior: the recorder is hard-stopped while
Bella thinks and speaks, so the user cannot interrupt. PH2 measured
the trigger on the real corpus; PH1 built the client; the streaming
feature built the interrupt action's seams (epoch, `cancel_turn_task`,
`tts.stop`).

**Measured trigger (PH2, binding — spike-c-evaluation.md, user
decision all-in Jev)**: question `"Is the speaker trying to interrupt
and take the turn?"`, window **1.0 s**, hop **0.5 s**, threshold
**p >= 0.6**, **3 consecutive windows**. Recorded costs: reactions
2/9 takes (~8%/reaction, known cost per spec), interrupts 5/7
(self-correcting), median trigger delay 1.17 s from speech onset.
Detector = Jev; the Silero contingency is CLOSED (presence-only
triggers fire on 9/9 reaction takes).

**Stances that govern this phase** (NOTES, user direction):
- **Old pipeline is negotiable** — restructure or DELETE
  recorder/session-manager code where the design comes out simpler;
  the 100 ms `last_recording` polling seam and the paused-recorder
  discipline are prime suspects.
- **The branch is the revert** — flags are development/degradation
  tools, not a permanent switchability contract. Flag-off paths must
  still work (measurement baseline, A/B) but simplicity beats
  switchability when they conflict.
- **The transcript records what was HEARD** (binding principle 2):
  an interrupted turn's assistant entry is the chunks handed to TTS
  before the interrupt; the unspoken remainder goes to the tracer,
  never to the model.

**Scope**: recorder monitor mode; the Jev interrupt detector; loop
wiring (detector lifecycle + interrupt action + utterance routing);
transcript fidelity. Degradation: a missing interrupt model never
breaks playback — barge-in degrades to OFF for that turn, traced.
Warmup needs no work: `jev_warmup_needed()` already covers
`barge_in()` (PH3TSK3).

## Tasks (in order)

- [x] **PH4TSK1 — recorder monitor mode**: capturing with the turn
  pipeline suppressed, bounded rolling buffer, window snapshot,
  interrupt-clip harvest (speech-boundary trim of the monitor buffer).
- [x] **PH4TSK2 — Jev interrupt detector**: the poll state machine —
  question/threshold/consecutive constants, streak logic,
  `interrupt.detect` trace, offline tests with fake decisions.
- [ ] **PH4TSK3 — loop wiring**: monitor from turn start (THINKING
  through `wait_until_done`, pre-first-audio included), interrupt
  action = the documented recipe, interrupting utterance routed as
  the next turn, degradation path, both stream-chat cells.
- [ ] **PH4TSK4 — transcript fidelity**: heard-only assistant entry
  on interrupted turns (chunk granularity, no tags), unheard remainder
  to the tracer; normal turns unchanged.

## Phase exit criteria

- All interrupt seams testable-green offline (fake decisions, fake
  recorder windows, mock TTS/streaming seams — no live audio).
- Speaking over Bella (with the flag ON) stops playback, no tail
  audio, no double-speak; the interrupting utterance becomes the
  next turn's input; reactions do not trigger at the tuned operating
  point (live check is PH5).
- Interrupted transcript is heard-only at chunk granularity; normal
  turns keep full-raw-text semantics.
- Endpoint failure mid-turn degrades to paused-recorder for that
  turn, traced; playback never breaks.
- Flag OFF: the loop behaves as the measurement baseline (today's
  hard-stop path); full suite green.
