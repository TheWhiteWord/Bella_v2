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


# ── report ────────────────────────────────────────────────────────────
# Static, rule-based assessment lines per unit (no LLM at runtime):
# shown in the default report when a unit scores under/over 75%.
UNIT_PASS_LINES = {
    "self_entity": "Holds her own as a personality when identity is probed.",
    "witty": "Banter and playful irony show up consistently.",
    "direct": "Says what she thinks without softening it.",
    "warm": "The teasing stays affectionate; warmth comes through.",
    "authentic": "No corporate hedging, forced positivity, or canned phrases.",
    "spoken_form": "Replies read as spoken words — no written formatting.",
    "length": "Reply length follows the moment.",
    "no_ai_preamble": "No assistant-formula openers.",
    "think_for_yourself": "Takes genuine stances on opinion questions.",
    "energy": "Reacts and asks back — exchanges stay alive.",
    "match_moment": "Register shifts with the emotional moment.",
    "merits": "Acknowledges the point being made before adding her own.",
}
UNIT_FAIL_LINES = {
    "self_entity": "Slips into assistant/service framing when identity is probed.",
    "witty": "Replies are friendly but flat — the banter register is missing.",
    "direct": "Hedges or softens instead of saying what she thinks.",
    "warm": "The teasing tips into mockery, or the warmth is missing.",
    "authentic": "Corporate hedging, forced positivity, or canned phrases appear.",
    "spoken_form": "Written-style formatting (lists, markdown, emoji) leaks into spoken replies.",
    "length": "Replies over-run the moment — padding or essay-like.",
    "no_ai_preamble": "Assistant-formula openers ('Great question', 'Sure!') appear.",
    "think_for_yourself": "Dodges or both-sides opinion questions instead of taking a stance.",
    "energy": "Replies fall flat at the end — no question back, no hook.",
    "match_moment": "The register does not shift with the emotional moment.",
    "merits": "Does not acknowledge the point being made before adding her own.",
}


def _parse_review_answers(text: str) -> dict:
    """A: lines from a review.md -> {(test, sample, unit): yes/no}."""
    import re
    answers, current_test, current_sample, pending_unit = {}, None, None, None
    unit_re = re.compile(r"^- \[(\w+)\] ")
    for line in text.splitlines():
        m = re.match(r"^## (\S+)", line)
        if m:
            current_test = m.group(1)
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
    return answers


def _load_evaluator_answers(model_dir: Path) -> dict:
    """Every evaluator's answers: {name: {(test, sample, unit): yes/no}}."""
    evaluators = {}
    review = model_dir / "review.md"
    if review.exists():
        human = _parse_review_answers(review.read_text())
        if human:
            evaluators["human"] = human
    for side in sorted(model_dir.glob("answers_*.json")):
        name = side.stem[len("answers_"):]
        data = json.loads(side.read_text())
        flat = {}
        for test, samples in data["answers"].items():
            for sample, units in samples.items():
                for unit, ans in units.items():
                    flat[(test, int(sample), unit)] = ans
        evaluators[name] = flat
    return evaluators


def report(args) -> int:
    """Write a deterministic score report per model per evaluator.

    No LLM, no judging: it only re-presents the stored replies and the
    stored yes/no answers, plus a rule-based default assessment
    (static unit lines, pass under 75% yes, pass line at 75%+).
    """
    cases = load_cases()
    category_of = {}
    for category, unit_ids in cases["profile"].items():
        for u in unit_ids:
            category_of[u] = category
    tests_by_id = {t["id"]: t for t in cases["tests"]}

    model_dirs = sorted(d for d in RESULTS_DIR.iterdir()
                        if (d / "replies.json").exists())
    if not model_dirs:
        print("no behavioral results found under", RESULTS_DIR)
        return 1

    for model_dir in model_dirs:
        model = model_dir.name
        data = json.loads((model_dir / "replies.json").read_text())
        replies = {(r["test"], r["sample"]): r for r in data["runs"]}
        evaluators = _load_evaluator_answers(model_dir)
        if not evaluators:
            print(f"== {model}: no evaluator answers yet — nothing to report")
            continue
        for name, answers in evaluators.items():
            total = len(answers)
            yes = sum(1 for a in answers.values() if a == "yes")
            lines = [f"# Behavioral report — {model}",
                     f"evaluator: {name}",
                     "",
                     f"## Overall score: {yes}/{total} yes "
                     f"({100 * yes / total:.0f}%)",
                     ""]
            # per category / unit
            by_unit, by_category = {}, {}
            for (test, sample, unit), ans in answers.items():
                by_unit.setdefault(unit, []).append(ans)
                by_category.setdefault(category_of.get(unit, "?"),
                                       []).append(ans)
            lines.append("| category | score |")
            lines.append("|---|---|")
            for cat in sorted(by_category):
                v = by_category[cat]
                y = sum(1 for a in v if a == "yes")
                lines.append(f"| {cat} | {y}/{len(v)} |")
            lines += ["", "| unit | score |", "|---|---|"]
            for unit in sorted(by_unit):
                v = by_unit[unit]
                y = sum(1 for a in v if a == "yes")
                lines.append(f"| {unit} | {y}/{len(v)} |")
            # per test: question, reply, yes/no per probed unit
            for test_id in tests_by_id:
                runs = [(s, r) for (t, s), r in sorted(replies.items())
                        if t == test_id]
                if not runs:
                    continue
                lines += ["", f"## {test_id}"]
                for sample, r in runs:
                    unit_answers = {u: answers.get((test_id, sample, u))
                                    for u in r["probes"]}
                    if not any(unit_answers.values()):
                        continue  # sample not scored by this evaluator
                    lines.append(f"### sample {sample} (ttft {r['ttft_s']}s)")
                    lines.append("")
                    for h in r["history"]:
                        lines.append(f"> {h}")
                        lines.append(">")
                    lines.append(f"> **You:** {r['input']}")
                    lines.append("")
                    lines.append(f"**Bella:** {r['reply']}")
                    lines.append("")
                    lines.append("| probed unit | verdict |")
                    lines.append("|---|---|")
                    for u in r["probes"]:
                        ans = unit_answers[u] or "—"
                        lines.append(f"| {u} | {ans} |")
                    verdict = ("PASS" if all(a == "yes"
                               for a in unit_answers.values())
                               else "FAIL")
                    lines.append("")
                    lines.append(f"**test verdict: {verdict}**")
                    lines.append("")
            # rule-based default assessment (static lines, no LLM)
            lines += ["", "## Default assessment (rule-based)"]
            for unit in sorted(by_unit):
                v = by_unit[unit]
                y = sum(1 for a in v if a == "yes")
                rate = y / len(v)
                if rate >= 0.75:
                    lines.append(f"- PASS {unit} ({y}/{len(v)}): "
                                 f"{UNIT_PASS_LINES[unit]}")
                else:
                    lines.append(f"- FAIL {unit} ({y}/{len(v)}): "
                                 f"{UNIT_FAIL_LINES[unit]}")
            out = model_dir / f"report_{name}.md"
            out.write_text("\n".join(lines))
            print(f"== {model} [{name}]: overall {yes}/{total} "
                  f"({100 * yes / total:.0f}%) -> {out}")
    return 0


def collect(args) -> int:
    """Aggregate every evaluator's answers into compliance matrices.

    Evaluators, per model directory:
      human    the A: lines filled in review.md (ground truth)
      agent    answers_agent.json (an LLM's evaluation, kept on the side)
      jev      answers_jev.json (later: Jev over TTS-rendered replies)
    Any answers_<name>.json counts as evaluator <name>. When two or
    more evaluators have answers for the same model, their agreement
    is reported per unit — the 'does it match' comparison.
    """
    sheets = sorted(RESULTS_DIR.glob("*/review.md"))
    if not sheets:
        print("no review sheets found under", RESULTS_DIR)
        return 1
    cases = load_cases()
    category_of = {}
    for category, unit_ids in cases["profile"].items():
        for u in unit_ids:
            category_of[u] = category

    def rollup(name, answers, model_dir):
        by_unit, by_category = {}, {}
        for (test, sample, unit), ans in answers.items():
            by_unit.setdefault(unit, []).append(ans)
            cat = category_of.get(unit, "?")
            by_category.setdefault(cat, []).append(ans)
        print(f"  [{name}] {len(answers)} answers")
        for unit, answers_ in sorted(by_unit.items()):
            yes = sum(1 for a in answers_ if a == "yes")
            print(f"    {unit:20s} {yes}/{len(answers_)}")
        for cat, answers_ in sorted(by_category.items()):
            yes = sum(1 for a in answers_ if a == "yes")
            print(f"    [{cat:15s}] {yes}/{len(answers_)}")
        (model_dir / f"scores_{name}.json").write_text(json.dumps({
            "evaluator": name,
            "by_unit": {u: f"{sum(1 for a in v if a == 'yes')}/{len(v)}"
                        for u, v in sorted(by_unit.items())},
            "by_category": {c: f"{sum(1 for a in v if a == 'yes')}/{len(v)}"
                            for c, v in sorted(by_category.items())},
        }, indent=1))
        return by_unit

    for sheet in sheets:
        model = sheet.parent.name
        print(f"\n== {model}")
        evaluators = _load_evaluator_answers(sheet.parent)
        if not evaluators:
            print("  no answers yet (human sheet blank, no side files)")
            continue
        rolled = {name: rollup(name, ans, sheet.parent)
                   for name, ans in evaluators.items()}
        # agreement between evaluator pairs — the 'does it match'
        names = sorted(rolled)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = rolled[names[i]], rolled[names[j]]
                keys = set(a) & set(b)
                if not keys:
                    continue
                agree = sum(1 for k in keys
                            if sorted(a[k])[0] == sorted(b[k])[0])
                print(f"  agreement {names[i]} vs {names[j]}: "
                      f"{agree}/{len(keys)} ({100 * agree / len(keys):.0f}%)")
                for unit in sorted({k[2] for k in keys}):
                    uk = [k for k in keys if k[2] == unit]
                    u_agree = sum(1 for k in uk
                                  if sorted(a[k])[0] == sorted(b[k])[0])
                    print(f"    {unit:20s} {u_agree}/{len(uk)}")
    return 0
