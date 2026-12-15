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

**Done 2026-12-15 (Vibe, directly; no microphone needed).**

**Jev cls contention re-measure** (script /tmp/jev_contention_probe.py;
probe asset = TTS-synthesized speech resampled to 16 kHz mono WAV;
question "Is anyone speaking in this audio?", noul):

| Condition | cold | median | p95 | max |
|---|---|---|---|---|
| Baseline (Jev alone), n=24 warm | 2393 ms (model load) | 14 ms | 16 ms | 36 ms |
| Under load (streaming chat + TTS synthesis concurrently, 3 rounds, n=2902) | — | 28 ms | 36 ms | **52 ms** |

- P(true) rock-stable at 0.965 across all 2926 probes — the decision
  itself is unaffected by load.
- **Worst case 52 ms under full quartet co-residency** — well under the
  earlier 60 ms single-load worst case, the 160 ms decision window,
  and the 500 ms cancel ceiling. No eviction spikes (a swap would show
  as hundreds of ms); the quartet co-exists as designed
  (10350 <= 15500).
- Cold 2393 ms is the one-time model load; stage-1 design keeps Jev
  resident, so this occurs at startup only.

**Acceptance walk (spec criteria, one by one):**

1. `tts.chunk` DURING chat generation (overlap) — **PASS**: 31/32
   during generation ON-run vs 0/21 OFF-run
   (/tmp/bella-ph5-on-captured.jsonl, PH5TSK2 brief).
2. First audio measurably sooner + sequential-sum-vs-measured logged —
   **PASS**: 0.85 s (ON) vs 4.88 s (OFF); stage sums match measured on
   both paths (0.3+0.37+0.18≈0.85; 0.3+4.47+0.10≈4.87).
3. Flag OFF = current loop behavior — **PASS**: streaming branch is
   additive; the non-streaming block is byte-identical (diff: import
   line only); PH1 chunker fix applies to both by design.
4. Streamed vs non-streamed chunk parity — **PASS**:
   `test_chunker_parity_with_batch`, 21 corpus texts x 4 granularities,
   including the live Mr./paragraph shapes added after the defect.
5. Number-safety on BOTH paths — **PASS after a live defect**: the
   abbreviation guard was dead for capitalized entries (merge-masked
   in tests) and a period glued to a paragraph break did not split;
   both found in PH5TSK2, fixed in db3dd39 with segment-level
   regression tests.
6. All existing + new tests — **PASS**: 186 passed, 2 deselected
   (live); thinking-tag exclusion, cancellation, flag matrix covered.
7. No interaction-semantics change — **PASS**: recorder pause/resume
   untouched; `wait_until_done` same placement both branches; consumer
   never reads recorder state.
8. (Seam 10 flag matrix ON/ON with barge-in) — **N/A-YET**: arrives
   with turn-taking stage 1; ON/OFF and OFF/OFF covered, the interrupt
   caller recipe recorded in NOTES.
9. (Spec post-Jev note: cls under streaming + TTS load) — **PASS**
   (table above).

**Verdict: the streaming feature is ACCEPTED** on the evidence above.
Remaining before merge to main: the user's acceptance of this record
and the plan's push-to-main decision (per-phase commits are on
dev/streaming).
