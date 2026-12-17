"""LLM technical suite — basic machine facts, no opinions.

Measures, per model, against the llama-swap plane (localhost:8080):

  boot_cold_s   cold-start cost: request -> first token when llama-swap
                must load the model (child killed first with --cold,
                or when the model is not resident). Includes the warm
                TTFT, which is subtracted for a load-only estimate.
  ttft_s        warm time-to-first-visible-token over --samples
  e2e_short_s   warm request -> LAST token of a short (~32 tok)
                reply over --samples: the full wait for a typical
                Bella-length response, delivered
  e2e_256_s     warm request -> last token of the fixed ~256-token
                generation: the wait for a long reply
                streaming probes (median / max), reasoning suppressed
                exactly like the app (reasoning_effort none).
  gen_speed     warm decode speed in content tokens/s over a fixed
                ~256-token generation.
  vram_mib      nvidia-smi used_memory of the model's llama-server
                child after a generation (weights + KV for the used
                context), plus total GPU memory.

Results: evaluation/llm/results/technical/<model>.json and a printed
summary. --report (no model run needed) renders every stored result
into the human-readable comparison page
evaluation/human_result/technical.html. Boot requires the model NOT
to be resident: pass --cold to make the entry point kill a resident
child first (llama-swap reloads on the next request).
"""
import json
import re
import subprocess
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results" / "technical"
SWAP_URL = "http://localhost:8080"
BASE_URL = SWAP_URL + "/v1/chat/completions"
PROBE_PROMPT = "Tell me a short story about a lighthouse keeper."
GEN_TOKENS = 256


def registry_params(model: str) -> dict:
    reg = json.loads((HERE / "models.json").read_text())
    return reg[model]["params"]


def running_models() -> list:
    with httpx.Client(timeout=5.0) as client:
        return httpx.get(f"{SWAP_URL}/running", timeout=5.0).json()["running"]


def child_pid(model: str):
    """PID of the model's llama-server child, via its proxy port."""
    for entry in running_models():
        if entry["model"] != model:
            continue
        port = entry["proxy"].rsplit(":", 1)[1]
        out = subprocess.run(
            ["ss", "-ltnp", f"sport = :{port}"],
            capture_output=True, text=True).stdout
        match = re.search(r"pid=(\d+)", out)
        if match:
            return int(match.group(1))
    return None


def kill_child(model: str) -> None:
    """Terminate the resident llama-server child; llama-swap unloads it."""
    pid = child_pid(model)
    if pid is None:
        return
    try:
        subprocess.run(["kill", str(pid)], check=True)
    except subprocess.CalledProcessError as e:
        print(f"  ! could not kill child pid {pid}: {e}")
        return
    for _ in range(50):  # wait for llama-swap to notice (up to 10 s)
        if not any(m["model"] == model for m in running_models()):
            return
        time.sleep(0.2)


def vram_mib(pid: int):
    out = subprocess.run(
        ["nvidia-smi", "--query-compute-apps=pid,used_memory",
         "--format=csv,noheader,nounits"],
        capture_output=True, text=True).stdout
    for line in out.strip().splitlines():
        p, mib = [x.strip() for x in line.split(",")]
        if int(p) == pid:
            return int(mib)
    return None


def gpu_total_mib() -> int:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.total",
         "--format=csv,noheader,nounits"],
        capture_output=True, text=True).stdout.strip()
    return int(out.splitlines()[0])


async def stream_generation(client, model, prompt, max_tokens, params):
    """One streamed generation; returns (ttft, text, tokens)."""
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "max_tokens": max_tokens,
        # App parity: Bella sends reasoning_effort none (llama_client.py)
        # so reasoning models do not burn the budget on thinking.
        "reasoning_effort": "none",
        **params,
    }
    t0 = time.perf_counter()
    ttft = None
    pieces = []
    async with client.stream("POST", BASE_URL, json=payload,
                             timeout=300.0) as r:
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
                pieces.append(piece)
    return ttft, "".join(pieces)


async def run(model: str, args) -> dict:
    params = registry_params(model)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = {"model": model, "params": params, "boot_cold_s": None,
           "ttft_s": [], "e2e_short_s": [], "gen_speed_tps": None,
           "e2e_256_s": None, "vram_mib": None,
           "gpu_total_mib": gpu_total_mib()}

    resident = any(m["model"] == model for m in running_models())
    if resident and not args.cold:
        print("  model resident and --cold not set: boot time skipped "
              "(run with --cold for a true cold start)")
    else:
        if resident:
            kill_child(model)
        async with httpx.AsyncClient() as client:
            ttft, text = await stream_generation(
                client, model, PROBE_PROMPT, 32, params)
        out["boot_cold_s"] = round(ttft, 2)
        print(f"  cold start: request -> first token {ttft:.2f}s")

    async with httpx.AsyncClient() as client:
        ttfts, totals = [], []
        for _ in range(max(1, args.samples)):
            t0 = time.perf_counter()
            ttft, text = await stream_generation(
                client, model, PROBE_PROMPT, 32, params)
            ttfts.append(ttft)
            totals.append(time.perf_counter() - t0)
            print(f"  warm ttft {ttft * 1000:.0f} ms, "
                  f"short reply delivered in {totals[-1]:.2f}s")
        out["ttft_s"] = [round(t, 3) for t in ttfts]
        out["e2e_short_s"] = [round(t, 2) for t in totals]

        t0 = time.perf_counter()
        ttft, text = await stream_generation(
            client, model, PROBE_PROMPT, GEN_TOKENS, params)
        e2e = time.perf_counter() - t0
        elapsed = e2e - ttft
        # approximate: assumes the generation ran the full token budget
        # (the probe prompt is open-ended enough to hit max_tokens)
        out["gen_speed_tps"] = round(GEN_TOKENS / elapsed, 1)
        out["e2e_256_s"] = round(e2e, 2)
        print(f"  decode ~{out['gen_speed_tps']} tok/s over {GEN_TOKENS} "
              f"tokens, long reply delivered in {e2e:.2f}s")

        pid = child_pid(model)
        if pid:
            out["vram_mib"] = vram_mib(pid)
            print(f"  vram {out['vram_mib']} MiB of {out['gpu_total_mib']} "
                  f"(pid {pid})")

    ttfts_sorted = sorted(ttfts)
    median = ttfts_sorted[len(ttfts_sorted) // 2]
    boot = out["boot_cold_s"]
    if boot is not None:
        print(f"  boot breakdown: {boot}s cold first-token, "
              f"~{boot - median:.2f}s of it model load")
    out["ttft_median_s"] = round(median, 3)
    out["ttft_max_s"] = round(ttfts_sorted[-1], 3)
    totals_sorted = sorted(totals)
    out["e2e_short_median_s"] = round(
        totals_sorted[len(totals_sorted) // 2], 2)
    out["e2e_short_max_s"] = round(totals_sorted[-1], 2)

    (RESULTS_DIR / f"{model}.json").write_text(json.dumps(out, indent=1))
    return out


def report(args) -> int:
    """Write the technical report to evaluation/human_result/.

    Deterministic, no LLM and no model run: the stored JSON results
    re-presented for direct visual reading — one comparison table
    over every measured model, then a note on what each metric
    means. One page for all models: technical facts are comparative.
    """
    import html as H
    import sys
    sys.path.insert(0, str(HERE))
    from report_style import REPORT_CSS, bar, human_dir

    stored = sorted(RESULTS_DIR.glob("*.json"))
    if not stored:
        print("no technical results found under", RESULTS_DIR)
        return 1
    docs = [json.loads(p.read_text()) for p in stored]

    def fmt(v, unit=""):
        return "—" if v is None else f"{v}{unit}"

    page = ["<h1>Technical report</h1>",
            "<p class='sub'>machine facts, no opinions — measured "
            "against the llama-swap plane (localhost:8080), reasoning "
            "suppressed exactly like the app</p>",
            "<h2>Model comparison</h2>",
            "<table class='units'>",
            "<tr><th>model</th><th>params</th><th>boot (cold)</th>"
            "<th>ttft median</th><th>ttft max</th><th>short reply</th>"
            "<th>long reply (256 tok)</th><th>decode</th>"
            "<th>vram</th></tr>"]
    for d in docs:
        params = ", ".join(f"{k} {v}" for k, v in
                           sorted(d.get("params", {}).items()))
        total = d.get("gpu_total_mib")
        vram = d.get("vram_mib")
        vram_cell = "—"
        if vram is not None and total:
            vram_cell = (bar(100 * vram / total, "#9aa5b1")
                         + f"{vram} of {total} MiB")
        page.append(
            f"<tr><td><b>{H.escape(d['model'])}</b></td>"
            f"<td>{H.escape(params)}</td>"
            f"<td>{fmt(d.get('boot_cold_s'), ' s')}</td>"
            f"<td>{fmt(d.get('ttft_median_s'), ' s')}</td>"
            f"<td>{fmt(d.get('ttft_max_s'), ' s')}</td>"
            f"<td>{fmt(d.get('e2e_short_median_s'), ' s')} "
            f"(max {fmt(d.get('e2e_short_max_s'), ' s')})</td>"
            f"<td>{fmt(d.get('e2e_256_s'), ' s')}</td>"
            f"<td>{fmt(d.get('gen_speed_tps'), ' tok/s')}</td>"
            f"<td>{vram_cell}</td></tr>")
    page.append("</table>")

    page += ["<h2>What is measured</h2>",
             "<ul class='assessment'>",
             "<li><b>boot (cold)</b> request -> first token when "
             "llama-swap must load the model (includes the warm "
             "TTFT; the load itself is that minus the warm TTFT)</li>",
             "<li><b>ttft</b> warm time-to-first-visible-token over "
             "the streaming probes (median / max)</li>",
             "<li><b>short reply</b> warm request -> last token of a "
             "short (~32 token) reply, the full wait for a typical "
             "Bella-length response (median / max)</li>",
             "<li><b>long reply</b> warm request -> last token of the "
             "fixed ~256-token generation</li>",
             "<li><b>decode</b> warm content tokens/s over a fixed "
             "~256-token generation</li>",
             "<li><b>vram</b> the model's llama-server child after a "
             "generation (weights + KV for the used context) vs total "
             "GPU memory</li>",
             "</ul>"]

    doc = ("<html><head><meta charset='utf-8'>"
           "<style>" + REPORT_CSS + "</style></head><body>"
           + "".join(page) + "</body></html>")
    out_dir = human_dir(HERE)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "technical.html"
    out.write_text(doc)
    print(f"== technical: {len(docs)} models -> {out}")
    return 0
