import os
import sys
import asyncio
import time
import subprocess
import json
import logging
from typing import Dict, Any

# Add project root to path
PROJECT_ROOT = "/media/theww/AI/Code/AI/Bella/Bella"
sys.path.append(PROJECT_ROOT)

from src.audio.whisper.faster_whisper_stt_tiny import transcribe_audio, get_whisper_model
from src.llm import llama_client
from src.audio.chatterbox_tts.chatterbox_tts import ChatterboxTTSWrapper

# Mocking audio file for transcription
TEST_AUDIO = os.path.join(PROJECT_ROOT, "src/debug/audio files/recording_20260108_004836.wav")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def get_vram_usage() -> int:
    """Get VRAM usage in MB using nvidia-smi."""
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,nounits,noheader"],
            encoding='utf-8'
        )
        return int(output.strip())
    except Exception as e:
        logging.error(f"Failed to get VRAM usage: {e}")
        return 0

def get_ram_usage() -> float:
    """Get RAM usage in MB."""
    try:
        # Using free command for a quick check on Linux
        output = subprocess.check_output(["free", "-m"], encoding='utf-8')
        lines = output.split('\n')
        mem_line = lines[1].split()
        return float(mem_line[2]) # Used memory
    except Exception as e:
        logging.error(f"Failed to get RAM usage: {e}")
        return 0

class PerformanceTracer:
    def __init__(self):
        self.stats = []

    def record(self, stage: str):
        vram = get_vram_usage()
        ram = get_ram_usage()
        self.stats.append({
            "stage": stage,
            "vram_mb": vram,
            "ram_mb": ram,
            "timestamp": time.time()
        })
        logging.info(f"[{stage}] VRAM: {vram}MB, RAM: {ram}MB")

async def run_performance_test():
    tracer = PerformanceTracer()
    
    print("\n" + "="*50)
    print("BELLA PERFORMANCE ASSESSMENT")
    print("="*50 + "\n")

    # 1. Baseline
    tracer.record("Baseline (System Idle)")
    
    # 2. Whisper STT
    print("\n--- Testing Whisper STT ---")
    if os.path.exists(TEST_AUDIO):
        start_time = time.time()
        text = await transcribe_audio(TEST_AUDIO)
        duration = time.time() - start_time
        print(f"Transcription took {duration:.2f}s: \"{text}\"")
        tracer.record("After Whisper STT")
    else:
        print(f"Warning: Test audio not found at {TEST_AUDIO}")

    # 3. Llama.cpp LLM
    print("\n--- Testing Llama.cpp LLM ---")
    start_time = time.time()
    try:
        response = await llama_client.generate(
            prompt="Hello, who are you and what is your current status? Keep it short.",
            model=None, # uses default
            timeout=30.0
        )
        duration = time.time() - start_time
        print(f"LLM Generation took {duration:.2f}s: \"{response[:100]}...\"")
        tracer.record("After LLM Inference")
    except Exception as e:
        print(f"LLM Test failed: {e}")

    # 4. Chatterbox TTS
    print("\n--- Testing Chatterbox TTS ---")
    start_time = time.time()
    try:
        # Check if Chatterbox is already known to fail or if we can try a lighter load
        tts = ChatterboxTTSWrapper()
        tracer.record("After Chatterbox Initialization")
        
        # Simulate a small TTS generation
        print("Generating speech...")
        await tts.generate_speech("This is a performance test for my AI companion.", stream=False)
        tts.stop()
        
        duration = time.time() - start_time
        print(f"TTS Generation and init took {duration:.2f}s")
        tracer.record("After TTS Generation")
        
        await tts.shutdown()
    except Exception as e:
        print(f"TTS Test failed: {e}")
        print("Note: TTS failure may be due to environment/driver mismatches (cuDNN).")
        # Estimate based on documentation if it fails
        tracer.record("After TTS (Failed - Estimated usage)")

    # Final Summary
    print("\n" + "="*50)
    print("PERFORMANCE SUMMARY")
    print("="*50)
    
    baseline = tracer.stats[0]
    for s in tracer.stats:
        vram_diff = s['vram_mb'] - baseline['vram_mb']
        ram_diff = s['ram_mb'] - baseline['ram_mb']
        print(f"{s['stage']:<30} | VRAM: {s['vram_mb']:>5} MB (+{vram_diff:>4}) | RAM: {s['ram_mb']:>5} MB (+{ram_diff:>4})")
    
    # Estimate Overhead for Agents
    # Each agent might need a small LLM call or context window.
    # If using local agents, VRAM is the main bottleneck.
    current_vram = tracer.stats[-1]['vram_mb']
    total_vram = 16 * 1024 # 16GB
    available_vram = total_vram - current_vram
    
    print("\n" + "-"*50)
    print(f"Total VRAM: {total_vram} MB")
    print(f"Estimated Available VRAM for Agents: {available_vram} MB")
    print("-"*50)
    
    if available_vram > 4000:
        print("Recommendation: You have plenty of VRAM (~4GB+) to add multiple async agents.")
        print("You could even run a secondary smaller model (e.g., Phi-3 or TinyLlama) just for agentic tasks.")
    elif available_vram > 1000:
        print("Recommendation: You have some headroom. Consider optimized/quantized agents or memory systems.")
    else:
        print("Recommendation: VRAM is tight. Consider deeper quantization of the main model or offloading some tasks to CPU.")

if __name__ == "__main__":
    asyncio.run(run_performance_test())
