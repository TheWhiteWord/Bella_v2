# Prompt refinement: unit tiers (core vs. persona)

## What

`Bella/src/config/prompts.yaml` gains a `prompt.tiers` metadata key that
classifies every prompt unit into one of two tiers:

- **core** — conversational fundamentals, always on. They make any
  voice chatbot sound natural and carry no personality of their own:
  `spoken_form`, `length`, `no_ai_preamble`, `energy`, `authentic`,
  `match_moment`, `merits`.
- **persona** — user-selectable dials that shape WHO the companion is.
  The app will later use this list to toggle units per user settings:
  `self_entity`, `think_for_yourself`, `direct`, `witty`, `warm`.

The change is metadata only: unit ids, unit text, and `assembly` are
untouched, so the assembled system prompt is byte-identical and the
golden literal in `Bella/tests/test_prompt_config.py` does not move.

## Why

Two different concerns were interleaved in one flat unit list:

1. Mechanics of natural spoken conversation — required for ANY
   companion persona, not a matter of taste.
2. Personality traits — a matter of taste; a user who wants a gentle,
   earnest companion should be able to deselect `witty` without losing
   the anti-AI-tell behavior that makes replies feel human.

Separating them means new units can be filed into the right tier on
arrival, and persona selection becomes a per-user settings concern
instead of a prompt-file edit.

## Decisions (settled with the user, 2026-12-17)

- `self_entity`: kept WHOLE as the persona tier's anchor, despite
  mixing a generic "AI entity with a personality, not a service"
  scaffold with trait words ("witty, outspoken, independent"). No
  split; text unchanged for now.
- `authentic`: core — "no corporate hedging, no forced positivity" is
  anti-AI-formulaic behavior, an AI-tell fix independent of
  personality.
- `match_moment`: core — emotional attunement is a conversational
  fundamental. Note: its text is written in Bella's traits ("banter
  gets your wit"); it is a REWORDING CANDIDATE to make it
  trait-agnostic when the research-driven text pass happens.
- `merits`: core — intellectual honesty (conceding a good point) is
  conversation quality any companion should have, even though it
  pairs naturally with the persona dial `think_for_yourself`.

## Constraints

- Unit ids are shared with `evaluation/llm/behavioral_cases.yaml` —
  tiers classify ids, they never rename them.
- The assembled prompt is byte-pinned by
  `Bella/tests/test_prompt_config.py`; any future TEXT change must
  update the golden literal in the same commit.
- The loader (`PromptConfig`) ignores `tiers` today; reading it for
  user-selectable persona is future app work, out of scope here.

## Status

- Phase 0 (this): tier classification added, tests green (302
  passed), assembled prompt unchanged.
- Pending: research on human-like conversational prompting (written +
  voice) is in flight; findings will land in `research/`. Text-level
  refinements to units will be PROPOSED from those findings before
  being applied, per the user's instruction.
