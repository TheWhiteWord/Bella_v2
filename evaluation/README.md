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
| `--first-stage` | `none` / `jev` / `llm` | behavioral: who answers the judge questions during the run. `none` (default) = results only, for external evaluation; `jev` = ask Jev every judge question over TTS-rendered replies; `llm` = the assessor model answers them (both write `answers.json`) |
| `--llm-assessment` | `true` / `false` | behavioral: `true` = stage 2, the final evaluation OVER the first stage's answers: per-reply review notes (unclear/borderline cases, disagreements with the stage-1 calls and why), a written per-category assessment and per-unit notes. Produces NO new verdicts; writes `assessment_<stage1>.json` |
| `--llm-assessor` | `default` / `self` / model id | which model assesses: `default` = `_default_assessor` in models.json (data, no code), `self` = the model under test, or an explicit model id |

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
and judges NOTHING itself. The persona prompt is decomposed into
categories x units (unit texts live in `src/config/prompts.yaml`,
shared with the app via `PromptConfig.get_unit()` — one source of
truth). Each test declares which units it probes; the output review
sheet asks, per probed unit, one generic question: "A speaker was
told: <unit>. Does their reply follow it?" You answer yes/no on the
`A:` lines. `--collect` aggregates every evaluator into per-unit /
per-category compliance matrices and, where two or more evaluators
overlap, reports their per-unit agreement.

Evaluators, per model directory (the multi-evaluator process):
- `human` — the ground truth: `A:` lines you fill in `review.md`
- machine — the stage-1 verdicts in `answers.json` (the file's
  content states the evaluator: jev or the assessor model)
- any legacy `answers_<name>.json` side file still counts as
  evaluator `<name>`
- `jev` — first stage (`--first-stage jev`): renders every reply
  with the app's TTS (same model + voice), resamples to mono
  16 kHz, and asks Jev each probed unit's judge question about
  the audio (p_true >= 0.5 = yes; probabilities stored for
  calibration against the human)
- `<assessor-model>` — first stage (`--first-stage llm`): the
  assessor model answers the judge questions itself (one JSON
  call per reply covering all its probed units)
- the LLM assessment — stage 2 (`--llm-assessment true`): a chat
  model reviews the FIRST STAGE's answers (Jev's when present,
  else its own): per-reply notes where a case is unclear or
  borderline or the call looks wrong (with which way it should
  go and why), plus one call per category for a written
  assessment and per-unit notes. Produces no new verdicts;
  writes `assessment_<stage1>.json` (named after the evaluator
  it reviews). The report switches its default assessment to
  "llm-assessed" and shows the notes as a "Judge notes" section
  under the unit scores

Results (plain names; who produced what lives in the file
contents): `llm/results/behavioral/<model>/{replies.json, review.md,
answers.json, assessment.json, scores.json}`. Human-readable reports
are written to `evaluation/human_result/`, one HTML per
`<suite>_<model>_<method>` (method = `jev`|`llm`, plus `-llm` when
an llm assessment was made over it; the human sheet is `human`).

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
