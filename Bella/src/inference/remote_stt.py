"""Remote speech-to-text client.

Sends recorded audio clips to an OpenAI-compatible transcription endpoint
(POST /v1/audio/transcriptions, multipart form) and returns the transcribed
text. All model loading, warm-up and GPU management live on the server side;
this module is a thin HTTP client.
"""
import os
import time
from typing import Optional

import httpx

from src.inference import config
from src.utility.tracer import tracer


async def transcribe_audio(audio_file: str, model: Optional[str] = None,
                           transport: Optional[httpx.AsyncBaseTransport] = None) -> Optional[str]:
    """Transcribe an audio file via the remote STT endpoint.

    Args:
        audio_file: Path to the audio file to transcribe (16-bit PCM WAV).
        model: Model id to request. If None, uses BELLA_STT_MODEL from config.
        transport: Optional httpx transport override (used by tests).

    Returns:
        Transcribed text, or None if transcription failed.
    """
    if not audio_file or not os.path.exists(audio_file):
        return None

    model = model or config.stt_model()
    if not model:
        print("Error: no STT model configured. Set BELLA_STT_MODEL in .env")
        return None

    url = f"{config.base_url('stt')}/audio/transcriptions"
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=120.0, transport=transport) as client:
            with open(audio_file, "rb") as f:
                response = await client.post(
                    url,
                    files={"file": (os.path.basename(audio_file), f, "audio/wav")},
                    data={"model": model},
                )
        response.raise_for_status()
        payload = response.json()
        text = payload.get("text") if isinstance(payload, dict) else None
        text = text.strip() if text else None
        tracer.timed("stt.clip", started, text=text)
        return text
    except httpx.HTTPStatusError as e:
        print(f"Error during transcription (HTTP {e.response.status_code}): {e.response.text[:200]}")
        return None
    except Exception as e:
        print(f"Error during transcription: {e}")
        return None
