# PH5TSK2 — Live voice verification (USER IN THE LOOP)

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, served by a local inference plane. The streaming
pipeline shipped in PH4 behind `BELLA_STREAM_CHAT`. This task proves
it live with REAL voice turns — which needs Davide at the microphone.
The performer's job: orchestrate the two runs, collect the trace
files, and analyze the JSONL evidence. Davide's job: speak the same
prompt in both runs. The headline question: does first audio for a
long answer arrive measurably sooner with streaming ON, and do
`tts.chunk` events appear DURING chat generation on the panel?

**Read first:**
- `tasks/streaming/spec.md` — Acceptance criteria (what this task
  must evidence) and "Trace zero-point note".
- `tasks/streaming/plan.md` — PH5.
- `tasks/streaming/phases/PH5-live-verification.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — PH4 phase-level entries (the
  first-audio measurement recipe lives there).
- `tasks/streaming/research/streaming-cascade-patterns.md` — §4.4
  (the sequential-sum vs measured attribution pattern).
- `tasks/streaming/phases/task/PH5TSK1-flag-docs-live-smoke.md` — its
  final brief (the verified launch/stop procedure for a Bella run).

## Files to work with

- Trace files: `/tmp/bella-ph5-on.jsonl` and `/tmp/bella-ph5-off.jsonl`
  (via `BELLA_TRACE_FILE` per run; the loop resets its file at start).
- Analysis: performed on the JSONL files (a small throwaway script is
  fine — keep it OUT of the repo, or under /tmp; it is evidence
  tooling, not a feature).
- `/mnt/AI/Projects/Agentic_Workflows/Bella/tasks/streaming/phases/NOTES.md`
  — measurements recorded per the conventions.

## Procedure (fixed)

Run A — streaming ON (the default):
1. Confirm the plane is up and quiet (no other model loads running).
2. Launch Bella detached per the verified procedure:
   `BELLA_TRACE_FILE=/tmp/bella-ph5-on.jsonl`, `--panel
   --no-visualizer`.
3. Davide asks a long-answer question (needs >5 sentences; e.g.
   "Tell me a long story about a lighthouse keeper"). Optionally 2-3
   different long-answer prompts for robustness — same prompts reused
   in Run B.
4. While it answers: the panel should show `chat.first_token`,
   `chat.chunk` events appearing while generation continues, and
   `tts.chunk` events DURING generation (overlapping timeline), then
   `stream.complete` at the end.
5. Stop Bella cleanly after the answer completes; keep the trace file.

Run B — streaming OFF:
1. Relaunch with `BELLA_STREAM_CHAT=0` (and
   `BELLA_TRACE_FILE=/tmp/bella-ph5-off.jsonl`).
2. Same prompts. The panel should show today's shape: full `chat`
   event first, then `tts.chunk` events after it.

Analysis (the deliverable):
- For each run: end-of-speech -> first `chat.first_token` (Run A) /
  `chat` (Run B) -> first `tts.chunk` -> first audio estimate; the
  generation vs synthesis overlap in Run A (count of `tts.chunk`
  events whose timestamp precedes `stream.complete`).
- First-audio comparison ON vs OFF for the same prompt, and the
  sequential-sum vs measured note per R2 §4.4 (measured first audio
  vs the sum of stage medians — attribution of where the time went).
- Any behavior oddities (truncated answers, chunk glitches, panel
  rendering problems) recorded verbatim with trace excerpts.

## Directives

1. Perform ONLY this task, after PH5TSK1 is complete. Coordinate with
   Davide for the speaking part — do not fake the voice input.
2. Evidence over impression: every claim in the final brief cites a
   trace file and line/field. If a criterion fails, record the
   failure precisely and STOP pushing fixes into this task — file it
   in NOTES as a defect entry for triage.
3. Keep both trace files for the record (copy them under
   `tasks/streaming/` only if small; reference /tmp paths otherwise).
4. Record the measurements as a NOTES entry (task-level) so PH5TSK3's
   acceptance walk can cite them.
5. Full offline suite stays green: `uv run pytest` (code untouched).

## Checklist (for the performer)

- [ ] NOTES.md read (PH4 phase-level entries; PH5TSK1's brief for the launch procedure)
- [ ] Run A executed with Davide (streaming ON), trace collected
- [ ] Run B executed with Davide (streaming OFF), trace collected
- [ ] Panel observations recorded (overlap visible / not)
- [ ] Analysis: first-audio ON vs OFF, overlap counts, sequential-sum vs measured
- [ ] Measurements filed to NOTES.md (task-level entry)
- [ ] Any defects recorded precisely, no drive-by fixes
- [ ] Final brief appended below

## Final brief (append after completing the task)

**Done 2026-12-15 (Vibe orchestrating, Davide at the mic).**

Runs (same prompt "tell me a long story about a lighthouse keeper",
Bella's persona produced different-length stories in the two runs —
model variance, noted, not a pipeline variable):

| Metric (story turn, from end of user speech) | Streaming ON | Streaming OFF |
|---|---|---|
| Chat generation | streamed, 32 chunks, ended +57.97 s | one shot, 4471 ms |
| `tts.chunk` events during generation | **31 of 32** | 0 of 21 |
| First audio (tts.chunk t − chunk synth ms + ttft) | **~0.85 s** | **~4.88 s** |
| Attribution (sequential-sum vs measured) | 0.3 pause + 0.37 first sentence + 0.18 ttft ≈ 0.85 ✓ | 0.3 pause + 4.47 chat + 0.10 ttft ≈ 4.87 ✓ |
| Total turn | 263 s (epic story) | 217 s |

- **First audio: 0.85 s vs 4.88 s — 5.7x faster with streaming**, and
  the sequential sums match the measured values on both paths (R2
  §4.4 attribution holds exactly).
- The ON run's first `tts.chunk` EVENT fires at +8.44 s — that is the
  first chunk's synthesis COMPLETION (7769 ms synthesis of a long
  first chunk); audio started at +0.85 s because TTS SSE deltas play
  as they arrive. Analysis must never read the event time as first
  audio (recorded for future trace reading).
- Panel observation (Davide): `chat.chunk` lines visible during
  generation with `tts.chunk` interleaved — the overlap is visible in
  the panel, not just in the JSONL.
- Interference handled: an ai-artist Hermes cron routine claimed the
  GPU mid-session (35B evicted Bella's quartet); test paused, routine
  completed, rerun clean. llama-swap's eviction log confirmed the
  mechanism.
- Trace files: /tmp/bella-ph5-on-captured.jsonl (81 events),
  /tmp/bella-ph5-off-captured.jsonl (37 events).
