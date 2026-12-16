# Model evaluation

Reusable harness for evaluating candidate models for Bella's slots
(chat LLM today; TTS, STT and the audio-decision model are future
types). One entry point, two choices:

```
env -u LD_LIBRARY_PATH uv run python evaluation/run_eval.py \
    --type llm --suite all [--model ID] [--cold] [--samples N]
```

| flag | values | meaning |
|---|---|---|
| `--type` | `llm` (only one today) | which slot to evaluate; one subpackage per type |
| `--suite` | `technical`, `behavioral`, `mechanics`, `all` | which test set to run |
| `--model` | id from `models.json`, or omit for all | which model |
| `--samples` | int (default 3) | samples per latency probe / per case |
| `--cold` | flag | technical: kill a resident model first so boot time is a true cold start |
| `--collect` | flag | behavioral: aggregate every evaluator's answers into compliance matrices |
| `--report` | flag | behavioral: write the deterministic HTML score report (overall bar + grade, category assessment bars, per-case runs with green/red marks) |
| `--decision-model` | `true` / `false` | behavioral: `false` (default) = results only, for external evaluation; `true` = also ask Jev every judge question over TTS-rendered replies (writes `answers_jev.json`) |
| `--llm-assessment` | `true` / `false` | behavioral: `true` = an LLM assessor evaluates the STORED replies (no regeneration): yes/no per probed unit + a written per-category assessment and per-unit notes |
| `--llm-assessor` | `default` / `self` / model id | which model assesses: `default` = `_default_assessor` in models.json (data, no code), `self` = the model under test, or an explicit model id |

## Test sets

### technical — machine facts, no opinions

Boot time (cold request -> first token, load estimated by subtracting
the warm TTFT), warm time-to-first-token over samples, decode speed
(tok/s), and VRAM of the loaded model's llama-server child (fits the
co-residency budget or not). Boot needs the model NOT resident: pass
`--cold`, or run when the model is unloaded. Results:
`llm/results/technical/<model>.json`.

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
- `agent` — an LLM's evaluation, kept on the side in
  `answers_agent.json` (never touches your sheet)
- any `answers_<name>.json` counts as evaluator `<name>`
- `jev` — wired: `--decision-model true` renders every reply with the
  app's TTS (same model + voice), resamples to mono 16 kHz, and asks
  Jev each probed unit's judge question about the audio (p_true >= 0.5
  = yes; probabilities stored for calibration against the human)
- `<assessor-model>` — wired: `--llm-assessment true` has a chat model
  judge the stored replies (one JSON call per reply covering all its
  probed units, then one call per category for a written assessment
  and per-unit notes). When Jev's answers exist, its verdicts are
  shown to the judge per reply and its unit scores per category, and
  the judge may write NOTES — borderline/unclear cases, disagreements
  with Jev and why — kept inside `assessment_<assessor>.json`
  (`reply_notes`) and shown as a "Judge notes" section under the unit
  scores in the report.
  Writes `answers_<assessor>.json` + `assessment_<assessor>.json`;
  the report switches its default assessment to "llm-assessed" and
  adds a unit-note column

Results:
`llm/results/behavioral/<model>/{replies.json,review.md,answers_*.json,scores_*.json}`.

### mechanics — Bella internal-pipeline cases (PROVISIONAL)

Cases tied to the internal turn-taking pipeline (interrupt handling,
turn states), ported from the PH5 digression. **The keyword
auto-verdicts are provisional and known to be fragile**; a rethink of
this suite is tracked work. Results: `llm/results/mechanics/`.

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
