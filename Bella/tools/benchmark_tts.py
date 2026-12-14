#!/usr/bin/env python3
"""Benchmark TTS models on the inference endpoint.

Measures, per model and voice:
  - whole-file synthesis: wall time, audio duration, real-time factor
  - streaming synthesis (where the model supports it): time to first audio
    and total wall time

The first request per model is a warm-up that pays any model load; timings
are reported for the warm requests that follow.

Usage (from the repo root):
    uv run python Bella/tools/benchmark_tts.py --model pocket_tts --voice alba \
        --model qwen3_tts --voice clara
"""
import argparse
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import httpx

from src.inference import config
from src.inference.remote_tts import _extract_delta_pcm, wav_to_pcm

DEFAULT_TEXT = ("I'm doing well today. I spent the morning reading about the "
                "weather and organizing my thoughts. How about you?")


async def voices_for(client, base_url, model):
    try:
        r = await client.get(f"{base_url}/audio/voices", params={"model": model})
        r.raise_for_status()
        return r.json().get("voices", [])
    except Exception:
        return []


async def bench_whole_file(client, base_url, model, voice, text):
    payload = {"model": model, "input": text, "voice": voice, "response_format": "wav"}
    t0 = time.perf_counter()
    r = await client.post(f"{base_url}/audio/speech", json=payload, timeout=300.0)
    wall = time.perf_counter() - t0
    r.raise_for_status()
    rate, pcm = wav_to_pcm(r.content)
    audio_s = len(pcm) / (rate * 2)
    return {"wall_s": wall, "audio_s": audio_s, "rtf": wall / audio_s if audio_s else 0}


async def bench_streaming(client, base_url, model, voice, text):
    """Returns None if the endpoint refuses streaming for this model."""
    payload = {"model": model, "input": text, "voice": voice, "stream_format": "sse"}

    async with client.stream("POST", f"{base_url}/audio/speech", json=payload,
                             timeout=300.0) as response:
        if response.status_code >= 400:
            await response.aread()
            return None
        t0 = time.perf_counter()
        ttft = None
        total_pcm = 0
        rate = config.tts_sample_rate()
        async for line in response.aiter_lines():
            now = time.perf_counter()
            if not line.startswith("data:"):
                continue
            data = line.split(":", 1)[1].strip()
            if not data or data == "[DONE]":
                continue
            pcm = _extract_delta_pcm(data)
            if pcm is None:
                continue
            if ttft is None:
                ttft = now - t0
            total_pcm += len(pcm)
        wall = time.perf_counter() - t0
    audio_s = total_pcm / (rate * 2)
    return {"ttft_s": ttft, "wall_s": wall, "audio_s": audio_s,
            "rtf": wall / audio_s if audio_s else 0}


def fmt(x):
    return f"{x:.2f}s" if x is not None else "-"


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", required=True,
                        help="Model to benchmark (repeatable)")
    parser.add_argument("--voice", action="append", default=[],
                        help="Voice per model, in the same order as --model "
                             "(default: the first voice each model exposes)")
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()

    base_url = config.base_url("tts")
    print(f"Endpoint: {base_url}")
    print(f"Text ({len(args.text)} chars): {args.text!r}\n")

    async with httpx.AsyncClient() as client:
        for i, model in enumerate(args.model):
            voice = args.voice[i] if i < len(args.voice) else None
            if not voice:
                voices = await voices_for(client, base_url, model)
                voice = voices[0] if voices else "default"
            print(f"=== {model} (voice: {voice}) ===")

            # Warm-up: pays the model load (and any exclusive-group swap)
            t0 = time.perf_counter()
            await bench_whole_file(client, base_url, model, voice, args.text)
            print(f"warm-up (model load included): {time.perf_counter() - t0:.2f}s")

            whole = []
            for _ in range(args.repeats):
                whole.append(await bench_whole_file(client, base_url, model, voice, args.text))
            wall = sum(w["wall_s"] for w in whole) / len(whole)
            audio = sum(w["audio_s"] for w in whole) / len(whole)
            rtf = sum(w["rtf"] for w in whole) / len(whole)
            print(f"whole-file : wall {fmt(wall)} | audio {fmt(audio)} | RTF {rtf:.2f}")

            streamed = await bench_streaming(client, base_url, model, voice, args.text)
            if streamed is None:
                print("streaming  : not supported (endpoint refused; model not in streaming mode)")
            else:
                stream_runs = [streamed]
                for _ in range(args.repeats - 1):
                    run = await bench_streaming(client, base_url, model, voice, args.text)
                    if run:
                        stream_runs.append(run)
                ttft = sum(s["ttft_s"] for s in stream_runs) / len(stream_runs)
                wall_s = sum(s["wall_s"] for s in stream_runs) / len(stream_runs)
                rtf_s = sum(s["rtf"] for s in stream_runs) / len(stream_runs)
                print(f"streaming  : TTFT {fmt(ttft)} | wall {fmt(wall_s)} | RTF {rtf_s:.2f}")
            print()


if __name__ == "__main__":
    asyncio.run(main())
