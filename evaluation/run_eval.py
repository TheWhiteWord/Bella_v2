"""Model evaluation for Bella — the single entry point.

Evaluates candidate models against the llama-swap plane, one axis for
the model slot and one for the test set:

  --type   which slot to evaluate. `llm` today; `tts`, `stt`, `decision`
           are future slots — each gets its own subpackage.
  --suite  which test set: `technical` (boot time, TTFT, tokens/s,
           VRAM), `behavioral` (system-prompt compliance; generates +
           emits a fillable human review sheet), `mechanics`
           (Bella-pipeline cases), `decision_model` (Jev turn-taking
           decisions over the recorded corpus), or `all`.

Run from the repo root:

    env -u LD_LIBRARY_PATH uv run python evaluation/run_eval.py \
        --type llm --suite all [--model ID] [--cold] [--samples N]

--model is a llama-swap model id from evaluation/<type>/models.json;
omit it to evaluate every registered model. --cold makes the
technical suite kill a resident model first so boot time is a true
cold start.

Extension contracts (see evaluation/README.md):
  - add a MODEL: llama-swap config entry + models.json record, no code.
  - add a TYPE: evaluation/<type>/ package whose technical.py and/or
    behavioral.py expose `async def run(models, args) -> summary dict`.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

EVAL_ROOT = Path(__file__).resolve().parent
REPO_ROOT = EVAL_ROOT.parent
sys.path.insert(0, str(REPO_ROOT))

SUITES = ("technical", "behavioral", "mechanics", "decision_model")


def load_registry(model_type: str) -> dict:
    """Read evaluation/<type>/models.json; every id is a llama-swap model."""
    path = EVAL_ROOT / model_type / "models.json"
    if not path.exists():
        print(f"no registry for type '{model_type}' "
              f"(expected {path}); nothing to evaluate")
        return {}
    registry = json.loads(path.read_text())
    # "_"-prefixed keys are metadata (e.g. _default_assessor), not models
    return {k: v for k, v in registry.items() if not k.startswith("_")}


async def run_suite(model_type: str, suite: str, models: list, args) -> list:
    """Import evaluation/<type>/<suite>.py and run it over the models."""
    module_path = EVAL_ROOT / model_type / f"{suite}.py"
    if not module_path.exists():
        print(f"suite '{suite}' not implemented for type '{model_type}' "
              f"({module_path} missing) — skipped")
        return []
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        f"evaluation.{model_type}.{suite}", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    summaries = []
    for model in models:
        print(f"\n==== [{model_type}/{suite}] {model}")
        summaries.append(await module.run(model, args))
    return summaries


async def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--type", default="llm",
                    help="model slot to evaluate (default: llm)")
    ap.add_argument("--suite", default="all",
                    choices=(*SUITES, "all"),
                    help="test set to run (default: all)")
    ap.add_argument("--model", default=None,
                    help="one model id from models.json (default: all)")
    ap.add_argument("--samples", type=int, default=3,
                    help="samples per case / per latency probe")
    ap.add_argument("--cold", action="store_true",
                    help="technical: kill a resident model first so "
                         "boot time is a true cold start")
    ap.add_argument("--collect", action="store_true",
                    help="behavioral: aggregate every evaluator's answers "
                         "into compliance matrices (no model needed)")
    ap.add_argument("--report", action="store_true",
                    help="write the deterministic HTML report into "
                         "evaluation/human_result/ from the stored "
                         "results (technical: model comparison; "
                         "behavioral: score report; no model run)")
    ap.add_argument("--first-stage", default="none",
                    type=str.lower, choices=("none", "jev", "llm"),
                    help="behavioral/mechanics: who answers the judge "
                         "questions "
                         "during the run. jev = Jev over TTS-rendered "
                         "replies; llm = the assessor model "
                         "(both answers.json); none = results "
                         "only, for external evaluation")
    ap.add_argument("--llm-assessment", default="false",
                    type=str.lower, choices=("true", "false"),
                    help="behavioral/mechanics: true = stage 2, the "
                         "LLM's final "
                         "evaluation OVER the first stage's answers "
                         "(review notes + written assessment; no new "
                         "verdicts)")
    ap.add_argument("--llm-assessor", default="default",
                    help="'default' (models.json _default_assessor), "
                         "'self' (the model under test), or an explicit "
                         "model id")
    args = ap.parse_args()

    if args.llm_assessment == "true":
        # dispatch to whichever loaded suite exposes stage 2
        import importlib.util
        suites = (args.suite,) if args.suite != "all" else SUITES
        status = 0
        for suite in suites:
            module_path = EVAL_ROOT / args.type / f"{suite}.py"
            if not module_path.exists():
                continue
            spec = importlib.util.spec_from_file_location(
                f"evaluation.{args.type}.{suite}", module_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if hasattr(module, "llm_assessment"):
                status = (await module.llm_assessment(args)) or status
        return status

    if args.collect or args.report:
        # dispatch to whichever loaded suite exposes the hook:
        # technical -> report, behavioral -> collect + report
        import importlib.util
        suites = (args.suite,) if args.suite != "all" else SUITES
        status = 0
        for suite in suites:
            module_path = EVAL_ROOT / args.type / f"{suite}.py"
            if not module_path.exists():
                continue
            spec = importlib.util.spec_from_file_location(
                f"evaluation.{args.type}.{suite}", module_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if args.collect and hasattr(module, "collect"):
                status = module.collect(args) or status
            if args.report and hasattr(module, "report"):
                status = module.report(args) or status
        return status

    registry = load_registry(args.type)
    if not registry:
        return 1
    if args.model:
        if args.model not in registry:
            known = ", ".join(sorted(registry))
            print(f"unknown model '{args.model}' for type '{args.type}'; "
                  f"registered: {known}")
            return 1
        models = [args.model]
    else:
        models = sorted(registry)

    suites = SUITES if args.suite == "all" else (args.suite,)
    for suite in suites:
        if suite == "decision_model":
            # one decision model, no chat-model axis: run once
            import importlib.util
            module_path = EVAL_ROOT / args.type / f"{suite}.py"
            spec = importlib.util.spec_from_file_location(
                f"evaluation.{args.type}.{suite}", module_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            print(f"\n==== [{args.type}/{suite}] decision model")
            await module.run(args)
            continue
        await run_suite(args.type, suite, models, args)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
