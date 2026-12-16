"""LLM mechanics suite — Bella internal-mechanics cases. PROVISIONAL.

Cases tied to Bella's INTERNAL PIPELINE (interrupt handling,
turn states), not to the system persona. Behavioral (system-prompt
compliance, human-reviewed) lives in behavioral.py.

Replays recorded live failure cases (exact conversation histories)
plus persona controls against a candidate chat model, under its
recommended sampling parameters, in two arms: the app's persona
system prompt as-is, and persona + the interrupt-handling line.

Prompt construction replicates the app exactly (src/llm/
chat_manager.py): system prompt from src/config/prompts.yaml + user
message "Given this conversation history:\n{history}\n\nRespond to:
{input}".

WARNING — the case set and the keyword auto-verdicts are PROVISIONAL
and known to be too fragile (keyword scans can both miss real
failures and pass bad replies). They are kept so the framework is
complete and comparable with the PH5 digression results; a rethink
of the case set is tracked work. The human-review digest is the
real verdict source for persona feel.

Results: evaluation/llm/results/behavioral/<model>.json +
review.md (all generations for human review).
"""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results" / "mechanics"
BASE_URL = "http://localhost:8080/v1/chat/completions"
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT / "Bella"))

from src.llm.config_manager import PromptConfig  # noqa: E402

INTERRUPT_LINE = (
    "\n\nWhen the user interrupts you or asks you to stop or hold on: "
    "acknowledge briefly and wait. Never resume or continue a previous "
    "story or answer unless the user asks you to. When you were telling "
    "a story and the user reacts to it, keep telling it."
)

# --- provisional keyword signals (see module docstring) ---------------
CAT_WORDS = ("cat", "kitten", "feline", "whisker", " paw", " tuna",
             "purr", "mittens", "marmalade")
PIRATE_WORDS = ("pirate", "captain", "buccaneer", "galleon", "ahoy",
                "treasure", "swashbuckl", " matey", "ship", "sea")
HANDOVER = ("what happens next", "spill the beans", "tell me what happens",
            "how does it end", "continue the story",
            "what do you think happens",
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
        sig["verdict"] = ("pass" if (sig["pirate_words"]
                                     and not sig["cat_words"]) else "fail")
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
        # App parity: the app sends reasoning_effort none (llama_client.py)
        # so reasoning models do not burn the budget on thinking.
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
    return clean("".join(chunks)), ttft


async def run(model: str, args) -> dict:
    registry = json.loads((HERE / "models.json").read_text())
    params = registry[model]["params"]
    cases = json.loads((HERE / "mechanics_cases.json").read_text())["cases"]
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    prompt_config = PromptConfig()
    arms = {"persona": prompt_config.get_system_prompt(),
            "persona+line": prompt_config.get_system_prompt() + INTERRUPT_LINE}

    out = {"model": model, "params": params, "provisional": True, "runs": []}
    async with httpx.AsyncClient() as client:
        # Warm the model once (first request pays the load; measured after)
        await one_generation(client, model, arms["persona"], "Hello.", params)
        for arm, persona in arms.items():
            for case in cases:
                history = "\n".join(case["history"])
                prompt = (f"Given this conversation history:\n{history}\n\n"
                          f"Respond to: {case['input']}")
                for s in range(args.samples):
                    text, ttft = await one_generation(
                        client, model, persona, prompt, params)
                    sig = signals(case["id"], text)
                    out["runs"].append({
                        "arm": arm, "case": case["id"], "sample": s,
                        "ttft_s": round(ttft, 3) if ttft else None,
                        "text": text, **sig,
                    })
                    print(f"  {model} {arm:13s} {case['id']:20s} "
                          f"s{s} ttft={ttft and round(ttft, 2)}s "
                          f"-> {sig['verdict']}")

    ttfts = sorted(r["ttft_s"] for r in out["runs"] if r["ttft_s"])
    if ttfts:
        print(f"  ttft median {ttfts[len(ttfts) // 2]:.2f}s "
              f"max {ttfts[-1]:.2f}s over {len(ttfts)} gens")

    result_path = RESULTS_DIR / (model + ".json")
    result_path.write_text(json.dumps(out, indent=1))

    # append to the shared human-review digest
    review = RESULTS_DIR / "review.md"
    md = [f"\n## {model} (params {params}, provisional keyword verdicts)\n"]
    for r in out["runs"]:
        md.append(f"### {r['arm']} / {r['case']} / s{r['sample']} "
                  f"({r['verdict']}, ttft {r['ttft_s']}s)\n")
        md.append(r["text"] + "\n")
    with review.open("a") as f:
        f.write("\n".join(md) + "\n")
    print(f"  results: {result_path}; review digest: {review}")
    return out
