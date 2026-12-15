# Turn-taking — implementation notes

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

Cross-feature entries from the streaming feature that this feature
consumes (context, already incorporated into the spec):

- Interrupt caller recipe (streaming PH4, phase-level): epoch + stop +
  `cancel_turn_task` — everything else is inside the streaming code.
- Jev cls under quartet load: median 28 ms, p95 36 ms, max 52 ms —
  the latency budget is measured, not assumed.
