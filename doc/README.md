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

## Documenting conventions

- Feature docs explain **why**, not only what: rejected alternatives
  and their measured reasons are part of the record.
- Numbers quoted in a doc (latency, thresholds) state where they were
  measured and against what.
- When a decision documented here changes, update the doc in the same
  change — the doc is part of the feature, not an afterthought.
- **Self-contained**: no links to development scaffolding (`tasks/`,
  roadmap files) — it will be removed; docs must stand alone.
- **Workflow-agnostic**: no references to how the feature was built
  (debugging history, tooling quirks) — describe the system, not the
  process that produced it.
- **Setup-agnostic**: no notes tied to a particular deployment
  (model management, server quirks, paths) — users run Bella against
  their own endpoints. Environment-specific findings live in the dev
  notes, not here.
