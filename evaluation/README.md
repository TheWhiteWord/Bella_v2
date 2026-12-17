# Model evaluation

Reusable harness for evaluating candidate models for Bella's slots
(chat LLM and the audio decision model today; TTS, STT are future
types). One entry point, two choices:

```
env -u LD_LIBRARY_PATH uv run python evaluation/run_eval.py \
    --type llm --suite all [--model ID] [--cold] [--samples N]
```

| flag | values | meaning |
|---|---|---|
| `--type` | `llm`, `decision_model` | which slot to evaluate; one subpackage per type |
| `--suite` | llm: `technical`, `behavioral`, `mechanics`; decision_model: `turn_taking`; or `all` | which test set to run (per type) |
| `--model` | id from `models.json`, or omit for all | which model |
| `--samples` | int (default 3) | samples per latency probe / per case |
| `--cold` | flag | technical: kill a resident model first so boot time is a true cold start |
| `--collect` | flag | behavioral: aggregate every evaluator's answers into compliance matrices |
| `--report` | flag | behavioral: write the deterministic HTML score report (overall bar + grade, category assessment bars, per-case runs with green/red marks) |
| `--first-stage` | `none` / `jev` / `llm` | behavioral: who answers the judge questions during the run. `none` (default) = results only, for external evaluation; `jev` = ask Jev every judge question over TTS-rendered replies (rendered with the ACTIVE PROFILE's TTS model/voice — the voice the user hears — and validated against the endpoint's voice list at run start); `llm` = the assessor model answers them (both write `answers.json`) |
| `--llm-assessment` | `true` / `false` | behavioral: `true` = stage 2, the final evaluation OVER the first stage's answers: per-reply review notes (unclear/borderline cases, disagreements with the stage-1 calls and why), a written per-category assessment and per-category notes. Produces NO new verdicts; writes `assessment.json` |
| `--llm-assessor` | `default` / `self` / model id | which model assesses: `default` = `_default_assessor` in models.json (data, no code), `self` = the model under test, or an explicit model id |
| `--build-questions` | flag | behavioral: ensure the primary-probe question sets only (check-before-eval) and exit — no reply generation. Needs the endpoint for missing/stale sets; hash-matched sets bypass offline |

## Test sets

### technical — machine facts, no opinions

Boot time (cold request -> first token, load estimated by subtracting
the warm TTFT), warm time-to-first-token over samples, decode speed
(tok/s), and VRAM of the loaded model's llama-server child (fits the
co-residency budget or not). Boot needs the model NOT resident: pass
`--cold`, or run when the model is unloaded. Results:
`llm/results/technical/<model>.json`; `--report` (no model run)
renders every stored result into the comparison page
`evaluation/human_result/technical.html`.

### behavioral — system-prompt compliance (human-evaluated)

Generates replies to the scripted test set (`behavioral_cases.yaml`)
and judges NOTHING itself. Probes reference CATEGORY ids from the
prompt catalog (`src/config/prompts.yaml`), resolved at runtime
against the ACTIVE PROFILE's composed categories
(`PromptConfig.composed_categories()`) — a profile variation changes
what is judged, with zero drift between what the model hears and what
it is judged against. Each test declares:

- `primary` probes — the input exists to make THIS category
  load-bearing; they are judged by the category's QUESTION SET: 3-5
  atomic yes/no items generated from the effective texts by the
  question builder (`question_builder.py`), stored under
  `llm/question_sets/` and ensured before any generation (see the
  question-builder section below). One review-sheet line per item
  (`[category#item id]`); the same item text goes to the human, Jev
  and the LLM assessor.
- `secondary` probes — side-checks while the input does something
  else; one fixed template interpolated at runtime with the
  category's effective texts: "A speaker was told: <texts>. Does
  their reply follow it?" (texts joined "; ").
- `needs_history` — probes whose judge question depends on prior
  turns: the item's judge prompt then carries a context block with
  the same history the model saw, scoped by the item's `context`
  field (`last_user_turn` / `full_dialogue`).

A category may be probed only if the active profile composes it with
at least one text (hard error at case-load, before any generation).
The active profile's name and the question-set provenance are
recorded in `replies.json`. You answer yes/no (or na — never scored
as failure) on the `A:` lines of the review sheet; `--collect`
aggregates every evaluator into per-category compliance matrices
(item verdicts roll up per category, hard-constraint items gate) and,
where two or more evaluators overlap, reports their per-category
agreement. The probe category IS the rollup category — per-unit
scoring is gone by design.

#### question builder (PH5)

Per primary-probed category, `question_builder.py` generates 3-5
ATOMIC yes/no items (positive, single-clause, <=30 words, no
unanchored intensifiers, prohibitions as separate positive-observable
items) from the category's effective texts plus 2-4 hand-written
calibration examples (`question_examples.yaml`, hashed into the build
inputs — never replies under judgment). A validator model (a
different registry model when available — `Gemma-4-E2B` while the
builder is the default assessor `Lexi_8B`) screens every
candidate; <3 valid after one retry quarantines the category (thinly
covered, reported, the run continues without it). Offline with no
valid set and generation unavailable, the run fails loudly, naming
the store path and `--build-questions`.

The store (`llm/question_sets/<category>.yaml`) is append-only with
full provenance: `{input_hash, items, n_candidates, n_valid,
generator, validator, prompt_version, model_snapshot, params,
generated_at, schema_version}`. `input_hash` keys on the category's
COMPOSED TEXTS (not the profile name — two profiles composing
identical texts share a set) plus builder prompt version, builder
model, params and the calibration-bank hash. Check-before-eval runs
automatically at run start, before any generation: hash match ->
bypass; missing -> create; changed -> regenerate ONLY the affected
category (unchanged entries and their history are kept). Explicit
curation: `--build-questions` ensures and exits without generating.

Coupling is recorded, not assumed away: every run's `replies.json`
carries the builder model, per-category ensure status and the
resolved items (hard flags included); the store entry carries the
builder/validator pair and the served model snapshot; the stage-1
evaluator is recorded in `answers.json`.

Evaluators, per model directory (the multi-evaluator process):
- `human` — the ground truth: `A:` lines you fill in `review.md`
- machine — the stage-1 verdicts in `answers.json` (the file's
  content states the evaluator: jev or the assessor model)
- any legacy `answers_<name>.json` side file still counts as
  evaluator `<name>`
- `jev` — first stage (`--first-stage jev`): renders every reply
  with the app's TTS using the ACTIVE PROFILE's model/voice (the
  voice the user hears; the profile voice is validated against the
  endpoint's list at run start), resamples to mono 16 kHz, and asks
  Jev every judge question about the audio — one per primary ITEM,
  one per secondary probe (p_true >= 0.5 = yes; probabilities stored
  for calibration against the human)
- `<assessor-model>` — first stage (`--first-stage llm`): the
  assessor model answers the judge questions itself (one JSON call
  per reply x probe — per item for primary probes, keyed
  `category#item id` in `answers.json`)
- the LLM assessment — stage 2 (`--llm-assessment true`): a chat
  model reviews the FIRST STAGE's answers (Jev's when present, else
  its own): per-reply notes where a case is unclear or borderline or
  the call looks wrong (with which way it should go and why), plus
  one batched call per probed category for a category note and a
  written per-category assessment. Produces no new verdicts; writes
  `assessment.json`. The report switches its default assessment to
  "llm-assessed" and shows the notes as a "Judge notes" section
  under the category assessment

Results (plain names; who produced what lives in the file
contents): `llm/results/behavioral/<model>/{replies.json, review.md,
answers.json, assessment.json, scores.json}` (replies.json records
the active profile name). Human-readable reports are written to
`evaluation/human_result/`, one HTML per `<suite>_<model>_<method>`
(method = `jev`|`llm`, plus `-llm` when an llm assessment was made
over it; the human sheet is `human`).

### mechanics — Bella internal-pipeline cases

Cases tied to the internal turn-taking pipeline (interrupt
handling, turn states, conversation-context tracking). Each case
replays an exact history plus one live input and declares PROBES:
yes/no judge questions answered per reply by every evaluator.
Handling cases carry a `human_like` probe next to the functional
one — the handling must not only be correct, it must feel like
something a person would do; transitions are judged softly (a brief
transitional nod to the old subject is fine and even human). Groups:
`interrupt` (stop/barge-in handling), `context` (history
understanding), `complex` (layered multi-turn exchanges). No persona
controls — behavioral covers persona compliance. Two arms per case:
the app's prompt as-is, and prompt + the interrupt-handling line.

Judging is staged like the behavioral suite (`--first-stage`,
`--llm-assessment`); the old provisional keyword auto-verdicts were
removed (they could both miss real failures and pass bad replies).
Results per model:
`llm/results/mechanics/<model>/{replies.json, review.md,
answers.json, assessment.json, scores.json}`; reports land in
`evaluation/human_result/mechanics_<model>_<method>.html`.

### decision_model — turn-taking decisions (Jev)

The decision-model type evaluates the model that makes Bella's
turn-taking decisions (Jev, `qwen_audio_jev`). The `turn_taking`
suite replays the recorded corpus (`decision_model/corpus/`, 40
labeled takes in 5 classes; see its MANIFEST.md) through Jev and
produces the metrics that decide the EOU parameters and the
stage-1 detector: stage 2 sweeps the EOU commit threshold against
the fixed 1.5 s timer (premature cuts on pause takes vs median
commit delay on turn takes), stage 1 measures window accuracy and
the best interrupt trigger. Audio and the raw decision cache are
local-only; the summary is committed. Results:
`decision_model/results/{evaluation_results.json,
evaluation_summary.json}`; report:
`evaluation/human_result/decision_model.html`. The standalone CLI
keeps trial knobs: `turn_taking.py --self-test/--limit/--reuse/
--full-windows`. No model axis — one run covers the decision
model; `models.json` registers it for reference.

## Contracts

**Add a model** — no code: register it in llama-swap's `config.yaml`
(vram capacity, flags like `--reasoning-budget 0` if needed), then
add an entry to `evaluation/llm/models.json` with the recommended
sampling params.

**Add a model type** (tts, stt, decision, ...) — create
`evaluation/<type>/` with `models.json` and one or both suite
modules. Each suite module must expose:

```python
async def run(model: str, args) -> dict   # one model; prints its summary
async def run(args) -> dict               # no model axis; runs once
```

The entry point discovers `evaluation/<type>/<suite>.py` by name, so
no registration list to maintain. `args` carries `--model/--samples/
--cold` verbatim; write results under `evaluation/<type>/results/
<suite>/`.

## Measurement notes (hard-won)

- The app sends `reasoning_effort: "none"` — both suites send it too.
  Without it you measure a reasoning model's THINKING phase, not the
  realtime budget (Gemma baseline: 2 s vs 33 ms).
- LFM2.5 ignores `reasoning_effort: none` entirely; it needs llama-
  server `--reasoning-budget 0` in its swap entry, and even then
  leaks a bare `</think/>` tag into content (the behavioral `clean()`
  strips it).
- llama-swap (this version) has no `/unload`; `--cold` SIGTERMs the
  model's llama-server child found via `/running` + `ss`, and the
  next request pays the reload.
