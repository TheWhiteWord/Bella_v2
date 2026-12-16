# PH2 — Spike C: real-audio evaluation

Part of `tasks/turn-taking/plan.md` (PH2); spec design piece 1. This
file lists the phase's tasks in general — detailed directives live in
the task files under `task/`.

**Why second**: PH1 built the decision client; this phase measures
Jev on REAL mic audio before any loop integration, so PH3's EOU
parameters and PH4's detector choice are data, not guesses. The
corpus gates both stages (spec piece 1).

**Method**: a guided recording tool produces a labeled corpus from
the real headset (the user performs the session following
`harness/SESSION-GUIDE.md`); an evaluation runner replays the corpus
through `jev_client` and computes the metrics; the report records the
GO/NO-GO decisions. Corpus audio is NOT committed (gitignored);
`corpus/MANIFEST.md` + `corpus/labels.json` are.

## Tasks (in order)

- [x] **PH2TSK1 — guided recording tool + session guide**:
  `harness/record_corpus.py` (interactive, five corpus classes,
  post-roll capture, labeled WAVs + manifest) and
  `harness/SESSION-GUIDE.md` for the user.
- [x] **PH2TSK2 — evaluation runner**: `harness/run_evaluation.py`
  — EOU-vs-timer simulation over turn/pause files, rolling-window
  stage-1 metrics over playback files, parameter sweeps, results
  tables.
- [x] **PH2TSK3 — recording session + report**: the user performs
  the session; the runner consumes the corpus; the report
  (`research/spike-c-evaluation.md`) records every GO/NO-GO with
  data.

## Phase exit criteria

- A labeled corpus exists in `corpus/` (gitignored audio, committed
  manifest + labels), covering all five classes at the guide's
  suggested counts.
- The runner produces the spec's metrics from the corpus: EOU
  premature-cut rate + end-detection delay vs the fixed timer;
  stage-1 balanced accuracy vs the ~90% bar; reaction false-trigger
  rate; discriminator question verdict; parameter sweeps.
- The report records the decisions PH3/PH4 task files must
  incorporate: EOU parameters, stage-1 detector model (Jev vs
  Silero), trigger parameters, discriminator question.
- The full app suite stays green (harness code is feature tooling,
  not app code; it must not break `uv run pytest`).
