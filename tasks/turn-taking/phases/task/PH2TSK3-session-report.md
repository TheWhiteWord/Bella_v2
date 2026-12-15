# PH2TSK3 — Recording session + Spike C report

Project: Bella, a realtime voice assistant against a local inference
plane. Feature: turn-taking; this task is the measurement itself —
the user performs the recording session, the runner consumes the
corpus, and the report records every decision. Plan:
`tasks/turn-taking/plan.md` (PH2); phase file:
`tasks/turn-taking/phases/PH2-spike-c-evaluation.md`.

One task at a time. Before starting, read `phases/NOTES.md` — all
entries, especially the PH1 phase-level finding (real mic captures
only). After finishing, append a final brief here and file
discoveries to NOTES.md.

## What happens

**USER PARTICIPATES.** The user performs the recording session with
`harness/record_corpus.py`, following `harness/SESSION-GUIDE.md`
(headset on, plane up, quiet room). The agent's role: prepare the
environment (plane reachable, playback story generated, tool smoke
green), run the tool alongside the user if they want, and stay out of
the way of natural performance — the corpus's value is the user
behaving as they really would with Bella, not acted speech.

Files:

- `tasks/turn-taking/research/spike-c-evaluation.md` — the report
  (committed).
- Inputs: the corpus (`corpus/labels.json` + WAVs),
  `corpus/evaluation_summary.json` from the runner.

## Directives

1. Before the session: verify `--check`, warm the plane (one Jev
   decision so cold-load is not in the numbers), generate the
   playback story if missing.
2. During: the user records the classes at the guide's suggested
   counts; encourage natural behavior over takes-perfect behavior.
3. After: run `run_evaluation.py` over the full corpus; the report
   cites the summary verbatim, records the decisions the spec
   demands, and states each with its evidence:
   - EOU vs fixed timer: premature-cut rate on `pause` files,
     end-detection delay on `turn` files; chosen EOU parameters
     (first-candidate delay, threshold, poll interval, max-wait
     ceiling).
   - Stage-1 detector GO/NO-GO: balanced accuracy vs the ~90% bar;
     chosen trigger (threshold, consecutive windows, window length);
     chosen discriminator question with the reaction-vs-interrupt
     separation numbers; reaction false-trigger rate at the chosen
     trigger. Detector model verdict: Jev windows or the Silero
     contingency — with the number that decided it.
   - Any corpus caveats (few takes, ambient noise, retakes) stated
     plainly.
4. The report ends with the parameters PH3/PH4 task files will
   incorporate — those task files are written AFTER this report
   exists (workflow rule: actual state, not predictions).
5. File discoveries to NOTES.md as phase-level entries under PH3/PH4
   (their tasks do not exist yet).
