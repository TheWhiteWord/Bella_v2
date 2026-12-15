# Streaming — implementation notes

Log of deviations and essential findings, appended by the agent as work
progresses. Entries come in exactly two kinds:

- **Task entries** (`### PHnTSKm — name`): filed under an *existing*
  task of the current phase — precise findings for that task.
- **Phase-level entries** (`### PHn (phase-level, forward-looking)`):
  filed when a task completes and the finding concerns a *future* phase
  whose tasks do not exist yet. When the next phase is tasked, its writer
  must read and incorporate these entries first.

The agent executing a task reads: entries for THAT task, plus
phase-level entries of its own phase and every earlier phase.

---

## PH1 — Batch chunker fix

(No entries yet.)
