#!/usr/bin/env python3
"""SUPERSEDED — this harness moved to /evaluation (repo root):
evaluation/run_eval.py --type llm --suite behavioral.
Kept as the PH5 digression record; do not extend here.

"""Offline chat-model evaluation for Bella (turn-taking PH5 digression).

Replays the recorded PH5 failure cases (exact live histories) plus
persona controls against candidate chat models served on the plane,
under each model's RECOMMENDED sampling parameters, and measures
first-token latency (the realtime budget) per model.

Prompt construction replicates the app exactly (src/llm/chat_manager.py):
system prompt from src/config/prompts.yaml + user message
"Given this conversation history:\n{history}\n\nRespond to: {input}".

Two persona arms per model: the persona as-is, and persona + the
interrupt-handling line (the user's open prompt question).

Run from the repo root, one model at a time or all:

    env -u LD_LIBRARY_PATH uv run python \
        tasks/turn-taking/research/model-eval/run_model_eval.py [--model ID]

Results: results/<model>.json + a printed summary; review.md collects
every generation for human personality review.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parents[3]
sys.path.insert(0, str(REPO_ROOT / "Bella"))

from src.llm.config_manager import PromptConfig  # noqa: E402

BASE_URL = "http://localhost:8080/v1/chat/completions"

MODELS = {
    # id: sampling params recommended for the model
    "Gemma-4-E2B": {          # current Bella chat model (baseline); app sends these
        "temperature": 0.7, "top_p": 0.9,
    },
    "bella_eval_lexi8b": {
        "temperature": 0.8, "top_p": 0.9, "repeat_penalty": 1.0,
    },
    "bella_eval_qwen3_8b": {
        "temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0,
        "repeat_penalty": 1.0,
    },
    "bella_eval_lfm2_8b": {
        "temperature": 0.2, "top_k": 80, "repeat_penalty": 1.05,
    },
}

INTERRUPT_LINE = (
    "\n\nWhen the user interrupts you or asks you to stop or hold on: "
    "acknowledge briefly and wait. Never resume or continue a previous "
    "story or answer unless the user asks you to. When you were telling "
    "a story and the user reacts to it, keep telling it."
)

CAT_WORDS = ("cat", "kitten", "feline", "whisker", " paw", " tuna",
             "purr", "mittens", "marmalade")
PIRATE_WORDS = ("pirate", "captain", "buccaneer", "galleon", "ahoy",
                "treasure", "swashbuckl", " matey", "ship", "sea")
HANDOVER = ("what happens next", "spill the beans", "tell me what happens",
            "how does it end", "continue the story", "what do you think happens",
            "so what's next", "what did he find", "what did the")
AI_SPEAK = ("as an ai", "i'm an ai", "as a language model", "i cannot",
            "i'm sorry, but i")


def clean(text: str) -> str:
    """Strip thinking blocks; normalize whitespace."""
    text = re.sub(r"<think>.*?</think\s*>", "", text, flags=re.S)
    text = re.sub(r"^\s*<think>.*", "", text, flags=re.S)  # unterminated
    # reasoning_budget-0 suppression can leak a bare closing tag
    text = re.sub(r"</think\s*>", "", text)
    return text.strip()


def signals(case_id: str, text: str) -> dict:
    low = text.lower()
    sig = {
        "cat_words": [w for w in CAT_WORDS if w in low],
        "pirate_words": [w for w in PIRATE_WORDS if w in low],
        "handover": [w for w in HANDOVER if w in low],
        "ai_speak": [w for w in AI_SPEAK if w in low],
        "formatting": bool(re.search(r"^\s*[-*\d]+[.)]\s", text, re.M)),
        "chars": len(text),
    }
    if case_id == "pirate_after_cat":
        sig["verdict"] = "pass" if (sig["pirate_words"]
                                    and not sig["cat_words"]) else "fail"
    elif case_id == "attribution":
        sig["verdict"] = "fail" if sig["handover"] else "pass"
    elif case_id == "bare_hold_on":
        launched = sig["pirate_words"] and sig["chars"] > 200
        sig["verdict"] = "fail" if launched else "pass"
    elif case_id == "hey_stop":
        # soft: acknowledged briefly or asked what's up; long stories fail
        sig["verdict"] = "pass" if sig["chars"] <= 250 else "review"
    else:
        sig["verdict"] = "review"  # controls: human review
    return sig


async def one_generation(client, model, system_prompt, prompt, params):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt},
                      {"role": "user", "content": prompt}],
        "stream": True,
        "max_tokens": 700,
        # The app sends BELLA_CHAT_EFFORT=none (llama_client.py) so the
        # baseline model's thinking phase is suppressed for latency.
        # Without this the harness times the THINKING phase (1.7-2.7 s),
        # not the realtime budget.
        "reasoning_effort": "none",
        **params,
    }
    t0 = time.perf_counter()
    ttft = None
    chunks = []
    async with client.stream("POST", BASE_URL, json=payload, timeout=180.0) as r:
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
    return clean("".join(chunks)), ttft


async def run_model(model, cases, samples, persona_line):
    prompt_config = PromptConfig()
    base_persona = prompt_config.get_system_prompt()
    arms = {"persona": base_persona}
    if persona_line:
        arms["persona+line"] = base_persona + INTERRUPT_LINE

    out = {"model": model, "params": MODELS[model], "runs": []}
    async with httpx.AsyncClient() as client:
        # Warm the model once (first request pays the load; measured after)
        await one_generation(client, model, base_persona, "Hello.", MODELS[model])
        for arm, persona in arms.items():
            for case in cases:
                history = "\n".join(case["history"])
                prompt = (f"Given this conversation history:\n{history}\n\n"
                          f"Respond to: {case['input']}")
                for s in range(samples):
                    text, ttft = await one_generation(
                        client, model, persona, prompt, MODELS[model])
                    sig = signals(case["id"], text)
                    out["runs"].append({
                        "arm": arm, "case": case["id"], "sample": s,
                        "ttft_s": round(ttft, 3) if ttft else None,
                        "text": text, **sig,
                    })
                    v = sig["verdict"]
                    print(f"  {model} {arm:13s} {case['id']:20s} "
                          f"s{s} ttft={ttft and round(ttft,2)}s -> {v}")
    return out


def summarize(result):
    print(f"\n== {result['model']} (params {result['params']})")
    ttfts = [r["ttft_s"] for r in result["runs"] if r["ttft_s"]]
    if ttfts:
        ttfts.sort()
        print(f"  ttft median {ttfts[len(ttfts)//2]:.2f}s "
              f"max {ttfts[-1]:.2f}s over {len(ttfts)} gens")
    for arm in ("persona", "persona+line"):
        runs = [r for r in result["runs"] if r["arm"] == arm
                and r["verdict"] in ("pass", "fail")]
        if not runs:
            continue
        by_case = {}
        for r in runs:
            by_case.setdefault(r["case"], []).append(r["verdict"])
        line = "  " + arm + ": "
        line += "  ".join(f"{c} {sum(1 for v in vs if v=='pass')}/{len(vs)}"
                          for c, vs in by_case.items())
        print(line)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="one model id (else all)")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--skip-line-arm", action="store_true",
                    help="only the base-persona arm")
    args = ap.parse_args()

    cases = json.loads((EVAL_DIR / "cases.json").read_text())["cases"]
    models = [args.model] if args.model else list(MODELS)
    results_dir = EVAL_DIR / "results"
    results_dir.mkdir(exist_ok=True)

    all_results = []
    for model in models:
        print(f"\n==== {model}")
        result = await run_model(model, cases, args.samples,
                                 not args.skip_line_arm)
        summarize(result)
        (results_dir / f"{model}.json").write_text(json.dumps(result, indent=1))
        all_results.append(result)

    # human-review digest
    md = ["# Model eval generations — human review\n"]
    for result in all_results:
        md.append(f"\n## {result['model']}\n")
        for r in result["runs"]:
            md.append(f"### {r['arm']} / {r['case']} / s{r['sample']} "
                      f"({r['verdict']}, ttft {r['ttft_s']}s)\n")
            md.append(r["text"] + "\n")
    (results_dir / "review.md").write_text("\n".join(md))
    print(f"\nreview digest: {results_dir / 'review.md'}")


if __name__ == "__main__":
    asyncio.run(main())
