---
name: bella-dev-workflow
description: How implementation work is organized in the Bella repo — the tasks/<feature>/ structure (spec, plan, phase files, task files, NOTES.md), one-phase-at-a-time execution, final briefs, and the feature-branch convention. Load before starting, tasking, delegating, or reviewing any implementation work in this repo.
user-invocable: false
---

# Bella development workflow

Bella is a realtime voice assistant (STT -> chat -> streaming TTS) served
by a local inference plane. This is how development work is organized in
this repo; the documents under `tasks/` are the authority for each
feature.

## Structure per feature (tasks/<feature>/)

```
tasks/<feature>/
├── research/            # research files (measured evidence, pinned sources)
├── spec.md              # the what and why — code-verified, gates everything
├── plan.md              # phases with checkmarks, practices, final decisions
└── phases/
    ├── NOTES.md         # deviations and findings (two entry kinds)
    ├── PHn-<name>.md    # phase file: task list in general + exit criteria
    └── task/
        └── PHnTSKm-<short-name>.md   # task file: detailed directives
```

## Execution rules

1. **One phase at a time.** Only the current phase has task files; the
   next phase is tasked only after the previous one is implemented and
   its tests are green. When tasking a new phase, read NOTES.md's
   phase-level entries FIRST and incorporate them into the new files.
2. **Reading set per task** (in order): `plan.md` (practices, where the
   task fits) -> the phase file -> the task file.
3. **One task at a time**, in the phase file's order.
4. **Before a task**: read `phases/NOTES.md` — entries filed against
   that task, plus phase-level entries of its phase and every earlier
   phase.
5. **After a task**: full suite green (`uv run pytest` from the repo
   root); append a **final brief** to the task file (what was done,
   files touched, test evidence, deviations); file discoveries to
   NOTES.md per the conventions below.

## NOTES.md conventions

- `### PHnTSKm — <name>` — task-level entry: precise, for an EXISTING
  task of the current phase.
- `### PHn (phase-level, forward-looking)` — findings that concern a
  FUTURE phase whose tasks do not exist yet. The writer of the next
  phase's task files must incorporate these first.

## Branches

One dev branch per feature (e.g. `dev/streaming`), committed as work
progresses. Push to main only when the feature is done and accepted; the
branch is kept for further integrations. Reverting a feature flag should
be a config change, not a code change.

## Project constants

- Roadmap: `Bella/docs/interaction_roadmap.md` — priorities plus the
  binding agent-awareness design principles (persona + faithful
  transcript; mechanics never enter the model's context).
- Tests: `Bella/tests/` (pytest + pytest-asyncio strict mode; live
  endpoint tests behind `-m live`).
- Inference plane: llama-swap on :8080; audio via audiocpp_server
  (audio.cpp); turn-taking model `qwen_audio_jev` reached via
  `POST :8080/upstream/qwen_audio_jev/v1/tasks/run` (top-level `"model"`
  key required).
