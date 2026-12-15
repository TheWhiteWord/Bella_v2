# PH5TSK3 — Jev contention re-measure + acceptance walk

## Context

Bella is a realtime voice assistant: STT -> chat -> streaming TTS on a
local inference plane, with the Jev-Tiny turn-taking model
(`qwen_audio_jev`) registered on the same plane. The earlier Jev
measurement (worst case 60 ms) covered cls during TTS synthesis only;
the spec's post-Jev note requires re-measuring with chat STREAMING +
TTS live concurrently — the quartet co-residency check. This task also
closes the feature: walking the spec's acceptance checklist with the
evidence collected in PH5TSK1/TSK2 and recording the verdict.

**Read first:**
- `tasks/streaming/spec.md` — Acceptance criteria (walk every item);
  "Interaction with turn-taking" post-Jev note.
- `tasks/streaming/plan.md` — PH5.
- `tasks/streaming/phases/PH5-live-verification.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — ALL entries; PH5TSK2's
  measurements are the acceptance evidence for the first-audio
  criteria.
- `tasks/turn-taking/approach-assessment.md` — the Jev route and the
  earlier contention numbers (the 60 ms worst case this task
  re-checks).
- `tasks/turn-taking/research/jev-http-route-survey.md` — the cls
  probe recipe (wire format, `audio_base64` raw base64, top-level
  "model" key).

## Files to work with

- Probe: throwaway script under /tmp (evidence tooling, not a
  feature); it drives the real endpoints over HTTP.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/tasks/streaming/spec.md`
  — the checklist being walked.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/tasks/streaming/phases/NOTES.md`
  — the measurements and the acceptance verdict recorded here.

## Directives

1. Perform ONLY this task, after PH5TSK2 is complete.
2. Jev contention re-measure (no microphone needed — HTTP only):
   - Build a ~2 s speech WAV (reuse whatever the Jev survey used —
     check the survey file for the probe asset; a TTS-synthesized
     clip via the plane is fine).
   - Baseline: N>=20 cls probes (the "is anyone speaking?" question)
     alone — cold first hit, then warm distribution.
   - Under load: the same probes while a STREAMING chat request
     (long-answer prompt via the streaming endpoint) AND a TTS
     synthesis (stream=True) run concurrently on the plane. Several
     rounds so the load and probes genuinely overlap.
   - Record: cold, warm median/p95/max for baseline vs under-load.
     Compare to the earlier 60 ms worst case; expected: still far
     under the 500 ms cancel budget and the 160 ms decision window.
3. Acceptance walk: go through the spec's acceptance criteria ONE BY
   ONE. For each: mark PASS / FAIL / NOT-APPLICABLE-YET with the
   evidence (test name + output, trace file + field, measurement
   number). Criteria that need the live voice runs cite PH5TSK2's
   traces. Anything the flag-matrix owns (e.g. recorder behavior
   unchanged) cites the code diff + tests.
4. The verdict goes in three places: this task's final brief (the
   full walk), a NOTES task-level entry (the numbers + verdict), and
   — if the feature is accepted — the plan's PH5 checkbox.
5. Defects found by the walk: recorded precisely, NOT fixed here.
   Triage decides: fix-in-follow-up or reopen a PH4 task.
6. Full offline suite stays green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (all entries; PH5TSK2's measurements binding)
- [ ] Jev cls baseline re-measured (cold, warm distribution, N>=20)
- [ ] Jev cls under streaming chat + TTS load measured (genuine overlap)
- [ ] Comparison to the 60 ms worst case recorded
- [ ] Spec acceptance criteria walked one by one with evidence
- [ ] Verdict recorded (final brief + NOTES; plan checkbox if accepted)
- [ ] Defects (if any) filed precisely, no drive-by fixes
- [ ] `uv run pytest` green
- [ ] Final brief appended below

## Final brief (append after completing the task)

(To be filled by the performer: measurements, the acceptance walk
with evidence per item, the verdict, deviations, and what remains.)
