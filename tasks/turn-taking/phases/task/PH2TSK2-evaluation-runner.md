# PH2TSK2 — Evaluation runner

Project: Bella, a realtime voice assistant against a local inference
plane. Feature: turn-taking; this task builds the corpus runner that
produces the Spike C metrics. Plan: `tasks/turn-taking/plan.md` (PH2);
phase file: `tasks/turn-taking/phases/PH2-spike-c-evaluation.md`.

One task at a time. Before starting, read `phases/NOTES.md` — entries
against this task plus every phase-level entry. After finishing,
append a final brief here and file discoveries to NOTES.md.

## What to build

`tasks/turn-taking/research/harness/run_evaluation.py` — reads
`corpus/labels.json`, replays every file through `jev_client`
(BELLA_JEV_BASE_URL honored), computes the spec's metrics, prints
result tables, and writes a machine-readable summary the report
(PH2TSK3) cites.

Files:

- `tasks/turn-taking/research/harness/run_evaluation.py`
- Consumes: `corpus/labels.json` + WAVs, `harness/record_corpus.py`'s
  label schema.
- Uses: `Bella/src/inference/jev_client.py` via sys.path insertion
  (the only app dependency; transport is already tested).

## Directives

1. **Stage-2 simulation over `turn` + `pause` files**: replay each
   file through webrtcvad (30 ms frames, the recorder's settings) to
   get speech/silence boundaries; at each candidate silence (0.4 s,
   spec piece 2) query Jev EOU on the last ~8 s tail ("Has the
   speaker finished their current conversational turn?"); commit when
   P >= threshold. Sweep threshold (e.g. 0.3-0.7) and report, per
   file: committed-at (ms from speech end), and for `pause` files
   whether it committed DURING the labeled pause (premature cut).
   Baseline: the fixed 1.5 s timer on the same VAD boundaries.
   Metrics: premature-cut rate (pause files), end-detection delay
   (turn files), both vs the timer.
2. **Stage-1 over playback files**: slice each into rolling windows
   (length x hop: sweep 1-2 s x 300-500 ms); for each window ask both
   questions (plain VAD + turn-seeking variant); ground truth from
   class + VAD-marked user-speech onset (for `playback-interrupt`):
   a window is positive iff it overlaps user speech per webrtcvad.
   Metrics: balanced accuracy vs the >= ~90% bar; reaction-class
   false-trigger rate at candidate (threshold, consecutive-windows)
   trigger settings; discriminator verdict (which question separates
   reaction from interrupt better, with numbers).
3. **Live decision budget**: sequential decisions are fine (28 ms
   median) but the corpus may be thousands of windows — print
   progress; a `--limit N` flag caps decisions per run.
4. **Output**: stdout tables (per-class metrics, sweeps) +
   `corpus/evaluation_results.json` (raw numbers, gitignored like
   the audio) + a compact `corpus/evaluation_summary.json`
   (committed: headline metrics + chosen parameters) that the report
   cites verbatim.
5. **No app code changes** — the runner is tooling; if `jev_client`
   needs a tweak, file a NOTES entry instead of editing app code.
6. Validation before real audio exists: the runner must run
   end-to-end on a synthetic self-test corpus it can generate
   (`--self-test`: writes tones/silence to a temp dir, labels them,
   runs the pipeline) — this validates plumbing, NOT accuracy
   (PH1's finding: synthetic audio measures nothing about Jev).
