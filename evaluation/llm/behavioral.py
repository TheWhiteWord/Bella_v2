"""LLM behavioral suite — system-prompt compliance. NO AUTO-EVALUATION.

Generates replies to the scripted test set (behavioral_cases.yaml)
under the model's recommended sampling parameters, app-exact prompt
construction, persona arm only. It judges NOTHING: the output is the
raw replies plus a fillable review sheet — each probed unit's judge
question with a blank answer line. The human evaluates by filling
yes/no on the "A:" lines.

Later, Jev gets asked the same questions over TTS-rendered replies
and is scored against the human's answers (wiring intentionally not
here yet).

Outputs per model (evaluation/llm/results/behavioral/<model>/):
  replies.json   raw generations (input, history, reply, ttft, probes)
  review.md      the fillable compliance sheet
  scores.json    written by collect() once the sheet is filled

Entry-point extras: `--collect` (no model needed) aggregates every
filled review.md into a per-category compliance matrix.
"""
import json
import time
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results" / "behavioral"
BASE_URL = "http://localhost:8080/v1/chat/completions"
REPO_ROOT = HERE.parents[1]

import sys
sys.path.insert(0, str(REPO_ROOT / "Bella"))
from src.llm.config_manager import PromptConfig  # noqa: E402


def load_cases() -> dict:
    return yaml.safe_load((HERE / "behavioral_cases.yaml").read_text())


async def one_generation(client, model, system_prompt, prompt, params):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt},
                     {"role": "user", "content": prompt}],
        "stream": True,
        "max_tokens": 700,
        # App parity: the app sends reasoning_effort none (llama_client.py)
        "reasoning_effort": "none",
        **params,
    }
    t0 = time.perf_counter()
    ttft = None
    chunks = []
    async with client.stream("POST", BASE_URL, json=payload,
                             timeout=180.0) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            try:
                delta = json.loads(line[6:])["choices"][0]["delta"]
            except (json.JSONDecodeError, KeyError, IndexError):
                continue
            piece = delta.get("content") or ""
            if piece:
                if ttft is None:
                    ttft = time.perf_counter() - t0
                chunks.append(piece)
    return "".join(chunks), ttft


def build_prompt(test: dict) -> str:
    """App-exact prompt construction (src/llm/chat_manager.py)."""
    history = "\n".join(test.get("history") or [])
    return (f"Given this conversation history:\n{history}\n\n"
            f"Respond to: {test['input']}")


async def run(model: str, args) -> dict:
    registry = json.loads((HERE / "models.json").read_text())
    params = registry[model]["params"]
    cases = load_cases()
    judge_q = cases["judge_question"]
    tests = cases["tests"]
    prompt_config = PromptConfig()
    persona = prompt_config.get_system_prompt()

    out_dir = RESULTS_DIR / model
    out_dir.mkdir(parents=True, exist_ok=True)

    runs = []
    async with httpx.AsyncClient() as client:
        # warm-up: first request pays the model load
        await one_generation(client, model, persona, "Hello.", params)
        for test in tests:
            prompt = build_prompt(test)
            for s in range(args.samples):
                reply, ttft = await one_generation(
                    client, model, persona, prompt, params)
                runs.append({
                    "test": test["id"], "sample": s,
                    "input": test["input"], "history": test.get("history") or [],
                    "reply": reply,
                    "ttft_s": round(ttft, 3) if ttft else None,
                    "probes": test["probes"],
                })
                print(f"  {test['id']:22s} s{s} ttft={ttft and round(ttft, 2)}s "
                      f"({len(reply)} chars)")

    (out_dir / "replies.json").write_text(
        json.dumps({"model": model, "params": params, "runs": runs}, indent=1))

    # fillable review sheet — the human's evaluation surface
    lines = [f"# Behavioral review — {model} (params {params})",
             "",
             "Answer each question with yes or no on the 'A:' line.",
             "Leave blank if unsure. Unit texts come from prompts.yaml",
             "(the same instructions the model actually received).",
             ""]
    for run_ in runs:
        lines.append(f"## {run_['test']}")
        lines.append(f"### sample {run_['sample']} (ttft {run_['ttft_s']}s)")
        lines.append("")
        for h in run_["history"]:
            lines.append(f"> {h}")
            lines.append(">")
        lines.append(f"> **You:** {run_['input']}")
        lines.append("")
        lines.append(f"**Bella:** {run_['reply']}")
        lines.append("")
        for unit_id in run_["probes"]:
            # unit texts end with their own period; the template adds
            # one — strip to avoid ".." in the rendered question
            unit = prompt_config.get_unit(unit_id).rstrip(".")
            q = judge_q.replace("{unit}", unit)
            lines.append(f"- [{unit_id}] {q}")
            lines.append("  A:")
        lines.append("")
    (out_dir / "review.md").write_text("\n".join(lines))
    print(f"  review sheet: {out_dir / 'review.md'}")
    return {"model": model, "generations": len(runs)}


def collect(args) -> int:
    """Aggregate every filled review.md into a compliance matrix."""
    import re
    sheets = sorted(RESULTS_DIR.glob("*/review.md"))
    if not sheets:
        print("no review sheets found under", RESULTS_DIR)
        return 1
    cases = load_cases()
    category_of = {}
    for category, unit_ids in cases["profile"].items():
        for u in unit_ids:
            category_of[u] = category

    for sheet in sheets:
        model = sheet.parent.name
        text = sheet.read_text()
        # test sections
        per_test, current_test, current_sample = {}, None, None
        pending_unit = None
        answers = {}  # (test, sample, unit) -> yes/no
        unit_re = re.compile(r"^- \[(\w+)\] ")
        for line in text.splitlines():
            m = re.match(r"^## (\S+)", line)
            if m:
                current_test = m.group(1)
                per_test.setdefault(current_test, 0)
                continue
            m = re.match(r"^### sample (\d+)", line)
            if m:
                current_sample = int(m.group(1))
                continue
            m = unit_re.match(line)
            if m:
                pending_unit = m.group(1)
                continue
            m = re.match(r"^\s*A:\s*(yes|no)\s*$", line, re.I)
            if (m and pending_unit and current_test
                    and current_sample is not None):
                answers[(current_test, current_sample, pending_unit)] = \
                    m.group(1).lower()
                pending_unit = None

        if not answers:
            print(f"\n== {model}: no answers filled yet ({sheet})")
            continue
        # per-unit roll-up
        by_unit = {}
        by_category = {}
        for (test, sample, unit), ans in answers.items():
            by_unit.setdefault(unit, []).append(ans)
            cat = category_of.get(unit, "?")
            by_category.setdefault(cat, []).append(ans)
        print(f"\n== {model} — {len(answers)} answers "
              f"({sheet.parent / 'scores.json'})")
        print("  per unit:")
        for unit, answers_ in sorted(by_unit.items()):
            yes = sum(1 for a in answers_ if a == "yes")
            print(f"    {unit:20s} {yes}/{len(answers_)}")
        print("  per category:")
        for cat, answers_ in sorted(by_category.items()):
            yes = sum(1 for a in answers_ if a == "yes")
            print(f"    {cat:15s} {yes}/{len(answers_)}")
        (sheet.parent / "scores.json").write_text(json.dumps({
            "model": model,
            "answers": [{"test": t, "sample": s, "unit": u, "answer": a}
                        for (t, s, u), a in sorted(answers.items())],
            "by_unit": {u: f"{sum(1 for a in v if a == 'yes')}/{len(v)}"
                        for u, v in sorted(by_unit.items())},
            "by_category": {c: f"{sum(1 for a in v if a == 'yes')}/{len(v)}"
                            for c, v in sorted(by_category.items())},
        }, indent=1))
    return 0
