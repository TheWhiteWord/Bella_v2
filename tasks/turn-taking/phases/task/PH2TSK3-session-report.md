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

## Final brief (2026-12-17)

**Done**: session executed by the user 2026-12-16 (39 takes; two
fumbled trial takes removed; 7 pause labels rebuilt from files after
a manual-retake cleanup lost rows — the recording tool's discard UX
is the culprit, noted below). Evaluation run over the full corpus:
242 EOU decisions + 10,518 window decisions, all cached in
evaluation_results.json. Report written:
`research/spike-c-evaluation.md` — every spec metric computed and
every GO/NO-GO decided with data.

**Verdicts**:
- Stage 2 GO: Jev 1/9 premature (a defensible 4.4 s gap) vs timer
  8/9; turn-end 0.4 s vs 1.5 s. Parameters fixed for PH3.
- Stage 1 GO on Jev intent (user decision, all-in Jev): turn-seeking
  trigger 0/5 silent, 2/9 reaction takes, 5/7 interrupts at 1.17 s
  median. Plain-VAD criterion (0.806 < 0.90 bar) recorded; Silero
  contingency closed with data (presence-only fires on 9/9
  reactions).
- Chosen operating point (consec 3) found by the post-hoc deep-dive;
  the runner's grid (consec 1-2) was too narrow — recorded in the
  report and NOTES for future runs.

**Deviation**: the report's trigger tables supersede the summary
  JSON's chooser rows (the JSON predates the consec-3 finding).

**Follow-ups filed**: NOTES phase-level parameters for PH3/PH4;
  Fish Audio survey (researcher still running at report time) noted
  as non-gating for PH3; tool discard-UX improvement (native
  "discard last take" instead of hand-editing labels) recorded as
  harness future work.

**Test evidence**: app suite untouched by this task (harness only);
  `uv run pytest` 223 passed after the session.
