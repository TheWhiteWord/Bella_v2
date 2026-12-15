# Bella documentation

User-facing documentation for the Bella application: what each feature
does, how it is configured, and why it is built the way it is.

## Layout

| Path | Content |
|------|---------|
| [`features/`](features/) | One document per feature: behavior, configuration, trace events, design decisions |
| `decisions/` | Architecture Decision Records (ADRs) — added when a decision is expensive to reverse |

## Related documentation elsewhere in the repository

These folders serve different audiences; keep the split clean:

- [`Bella/README.md`](../Bella/README.md) — usage, full configuration
  reference (`.env` variables), component overview.
- [`Bella/docs/`](../Bella/docs/) — development working notes:
  research summaries and evaluations (TTS options, turn-taking model
  notes, GUI internals).
- [`tasks/`](../tasks/) — feature workflow: specs, plans, phase/task
  files and implementation NOTES. The authority while a feature is in
  flight; the finished state of a feature is summarized into
  `doc/features/`.

## Documenting conventions

- Feature docs explain **why**, not only what: rejected alternatives
  and their measured reasons are part of the record.
- Numbers quoted in a doc (latency, thresholds) state where they were
  measured and against what.
- When a decision documented here changes, update the doc in the same
  change — the doc is part of the feature, not an afterthought.
