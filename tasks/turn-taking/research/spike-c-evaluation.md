# Spike C evaluation — real-audio results (2026-12-17)

The gate measurement for both turn-taking stages, run on the real
headset corpus (39 takes, recorded 2026-12-16 by the user following
`harness/SESSION-GUIDE.md`; see `corpus/MANIFEST.md`). Every number
below is a Jev decision over the user's actual voice — 242 EOU poll
decisions and 10,518 rolling-window decisions (10,760 plane queries,
~28 ms each warm). Raw decisions: `corpus/evaluation_results.json`
(gitignored); machine summary: `corpus/evaluation_summary.json`.

## Corpus

| Class | Takes | Notes |
|---|---|---|
| turn | 9 | scripted variety: wh/yes-no questions, requests, answers, remarks, short (5.4-10.4 s each) |
| pause | 9 | mid-sentence gaps 1.1-4.2 s (deliberate thinking hesitations) |
| playback-silent | 5 | controls, 32-106 s, near-zero headset bleed (rms 0.0004-0.0037) |
| playback-interrupt | 7 | early/mid/late; corrections, topic shifts, pushback |
| reaction | 9 | laugh, sympathy, amusement, self-aside, surprise, mixed (2-9 reactions per take) |

Caveats: 7 pause labels were rebuilt from files after a manual-retake
cleanup lost them (notes marked "recovered"); pause_008's gap (1.1 s)
sits below the fixed timer's threshold, so it cannot demonstrate the
timer's failure; one scripted turn slot was consumed by a retake (9
turns, not 10).

## Stage 2 (EOU endpointing) — GO

Simulation: the recorder's exact VAD boundaries, candidate silence at
0.4 s, EOU poll every 0.4 s, 8 s question tail, force ceiling 5 s,
fixed 1.5 s timer as the baseline.

| | premature cuts (9 pause takes) | median turn-end delay (9 turns) |
|---|---|---|
| Fixed 1.5 s timer | **8/9** | 1.5 s |
| Jev EOU, thresholds 0.3-0.7 | **1/9 — identical at every threshold** | **0.4 s** |

- Every hesitation up to 3.3 s held. The one cut: pause_010's
  4.4 s mid-sentence gap — Jev answered "finished" at p=0.98, four
  seconds into the silence. Defensible (a human listener wavers
  there too, and the 5 s ceiling forces a commit anyway).
- Turn-end detection is 1.1 s FASTER than the fixed timer while
  holding through thinking pauses it butchers. This is the stage-2
  case, measured.

**EOU parameters for PH3** (the sweep is flat across thresholds, so
the mid-point is picked): threshold **0.5**, candidate delay **0.4 s**,
poll interval **0.4 s**, force ceiling **5 s**, tail **8 s**. Commit
sources: `timer` (fallback) | `eou` | `eou-force`.

## Stage 1 (barge-in) — GO on Jev intent, with recorded costs

**The pre-decided criterion failed, and the data explains why it was
the wrong criterion.** Jev as a plain presence detector ("Is anyone
speaking?") scored **0.806 balanced accuracy** (bar: >= 0.90; TPR
0.660, TNR 0.953 — it under-detects speech, not the reverse). The
pre-agreed contingency was Silero — but Silero is a pure presence
detector and the corpus proves presence is not the problem: reactions
and interruptions are both "user making sounds while Bella talks".
Any presence-only trigger fires on every reaction: measured, the plain
question trigger caught 7/7 interrupts at 0.83 s median delay but
false-fired on **9/9 reaction takes** — Bella's story would stop every
time the user laughed at it. Silero alone reproduces this failure.

**The working discriminator is intent.** The turn-seeking question
("Is the speaker trying to interrupt and take the turn?") separates
the classes:

| Trigger (turn-seeking) | Result |
|---|---|
| Silent controls | **0/5 false-fires — perfect** |
| Reaction takes | **2/9 false-fire** (~8% per individual reaction; both fires were dense/long takes) |
| Interrupt takes | **5/7 detected**, delays 0.97-1.34 s, median **1.17 s** |
| Missed interrupts | 2/7 — self-correcting (the user repeats; a missed interrupt is benign, a false one kills the story) |

**Decision (user, 2026-12-17): all-in on Jev.** The stage-1 detector is
the Jev turn-seeking trigger — one model, the original project
preference, and the only measured intent sensor in the option space.

**Trigger parameters for PH4**: question "Is the speaker trying to
interrupt and take the turn?", window **1.0 s**, hop **0.5 s**,
threshold **p >= 0.6**, **3 consecutive windows** (~>= 2 s of sustained
intent before the interrupt commits). Known costs, recorded per the
spec's provision: ~8% of reactions interrupt (per-reaction), ~29% of
interrupts need repeating, interrupt latency ~1.2 s. The question text
is a free variable — PH5 live testing may tune the wording; a better
phrasing could shift the whole tradeoff curve.

**Measurement tooling note**: the runner's own sweep grid (consecutive
1-2) missed the chosen operating point (consecutive 3, found by the
ad-hoc deep-dive over the cached decisions); future runner runs must
include consecutive 3 in the grid. The summary JSON's "best trigger"
rows pre-date this finding and are superseded by this report.

## Decisions recorded (for PH3/PH4 task files)

1. **Stage 2: GO.** EOU parameters as above; fallback to the fixed
   timer on unreachable/timeout/cold-model (a cold Jev is a decision
   timeout, never a crash — PH1 NOTES).
2. **Stage 1: GO on Jev turn-seeking** at the parameters above, costs
   recorded. Silero contingency is CLOSED — superseded by the intent
   finding, with data.
3. Both stages keep webrtcvad as the frame-level listening boundary
   (spec non-goal, unchanged).

## Open items

- Fish Audio realtime1-mini-atd survey (Hermes researcher, running at
  report time) — its turn/backchannel token vocabulary may inform
  PH4's question wording or stage-3 backchannel work; integrate on
  arrival, does not gate PH3.
- The two reaction false-fires (reaction_001, reaction_006) are worth
  listening to once during PH5 live tuning — if they are sustained
  laughter, a longer consecutive requirement trades latency for
  reaction safety (4 consecutive is untested; grid noted above).
