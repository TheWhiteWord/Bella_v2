# Bella System Capability Assessment
**Date:** January 8, 2026
**Hardware:** RTX 4070 Ti SUPER (16GB VRAM) | 32GB DDR5 RAM

## 1. Current Performance Baseline
The system is currently stable and running the "High Quality" configuration.

| Component | model | VRAM Usage | Status |
| :--- | :--- | :--- | :--- |
| **STT** | Whisper Faster (Small) | ~480 MB | **Optimal** |
| **LLM** | Llama 3.1 8B (Q8_0) | ~8.9 GB | **High Quality** |
| **TTS** | Chatterbox-Turbo | ~3.0 GB | **Stable** |
| **System Overhead** | Linux Display/OS | ~400 MB | **Normal** |
| **TOTAL LOAD** | | **~12.8 GB** | **80% Utilized** |

**Current Headroom:** ~3.2 GB VRAM | ~23 GB RAM

---

## 2. Expansion Roadmap

### ✅ Memory System (RAG)
*   **Feasibility:** 100% (No Impact)
*   **Strategy:** Use the 32GB System RAM.
*   **Implementation:** Store long-term memories in `ChromaDB` or `Qdrant`.
*   **Cost:** Negligible VRAM (~300MB for embeddings).

### ✅ Async Agents (Web Search / Tool Use)
*   **Feasibility:** High
*   **Strategy:** 
    *   **Option A (Shared Model):** Use the existing Llama 8B model to handle agent tasks. Overhead is only context tokens.
    *   **Option B (Dedicated Model):** Load a secondary **Llama-3.2-1B (Quantized)**. It uses ~1.2 GB VRAM and can run tasks in the background without making the main voice wait.

### ⚠️ Larger Brain (12B - 14B Models)
*   **Feasibility:** Moderate
*   **Strategy:** If you switch to **Qwen2.5-14B** or **Mistral-Nemo 12B**, you will hit ~14.5 GB VRAM.
*   **Trade-off:** This leaves very little room for background agents.

---

## 3. Optimization Tips (The "Panic Buttons")

If the system starts to feel sluggish or runs out of VRAM as you add agents:

1.  **Main Model Quantization:** Switch the main 8B model from `Q8_0` to `Q6_K`. 
    *   **Result:** Save **~2.0 GB VRAM** with zero noticeable loss in personality.
2.  **Context Management:** Limit the LLM context to 8192 tokens in `models.ini`.
    *   **Result:** Prevents "VRAM creep" during long conversations.
3.  **STT Quantization:** Ensure Whisper is running in `int8` (Current status: Yes).

## 4. Environment Maintenance Note
*   The environment currently has "ghost" cuDNN libraries (May 2025) in `lib/` required by Whisper.
*   **Do not delete `/home/theww/miniconda3/envs/bella/lib/libcudnn*`** unless you are prepared to re-build/re-install `faster-whisper`.
*   The current "Mismatch" error is cosmetic for the LLM/STT but causes the custom performance script to crash during TTS phase. The actual app remains functional.
