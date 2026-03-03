"""Tests for Qwen3-TTS wrapper and generation time (TTFA).

This requires the `qwen-tts` and `flash-attn` packages.
Run this script to benchmark Time-To-First-Audio (TTFA) for your companion's needs.
"""
import os
import sys
import time
import asyncio
import pytest
import logging

# Ensure project root is in pythonpath
PROJECT_ROOT = "/media/theww/AI/Projects/Agentic_Workflows/Bella/Bella"
if PROJECT_ROOT not in sys.path:
    sys.path.append(PROJECT_ROOT)

from src.audio.qwen_tts.qwen_tts import QwenTTSWrapper

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("test_qwen_tts")

@pytest.mark.asyncio
async def test_qwen_initialization_and_latency():
    """Test loading the model and benchmarking TTFA."""
    print("\n--- Starting Qwen3-TTS Latency Test ---")
    
    # Measure initialization time
    init_start = time.time()
    try:
        wrapper = QwenTTSWrapper(model_id="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
    except Exception as e:
        pytest.skip(f"Could not load Qwen3-TTS. Missing dependencies? {e}")
        return
        
    init_time = time.time() - init_start
    print(f"Model Initialization & Conditionals Time: {init_time:.2f} seconds")
    
    assert wrapper.model is not None
    assert wrapper.voice_clone_prompt is not None, "Voice prompt failed to build"
    
    test_text = "Good morning! This is a quick test to see how fast I can respond using Qwen3 TTS."
    
    print(f"Generating phrase: '{test_text}'")
    
    start_time = time.time()
    
    # We await the generate_speech which buffers it
    await wrapper.generate_speech(
        text=test_text,
        stream=False, # single shot to test generation of full sentence
        language="English"
    )
    
    generation_time = time.time() - start_time
    print(f"Time to Generate & Buffer Audio: {generation_time * 1000:.2f} ms")
    
    # Let it play out a little bit
    await asyncio.sleep(2)
    
    await wrapper.shutdown()
    print("--- Test Complete ---")

if __name__ == "__main__":
    asyncio.run(test_qwen_initialization_and_latency())
