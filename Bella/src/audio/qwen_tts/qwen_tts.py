"""Qwen3-TTS wrapper for voice synthesis.

This module provides a wrapper around the Qwen3-TTS model for real-time 
voice synthesis with zero-shot voice cloning. Uses PipeWire/PulseAudio for audio output.
"""
import os
import asyncio
import tempfile
import wave
import subprocess
import logging
import re
import numpy as np
import torch
import soundfile as sf

# Redirect Hugging Face cache to external drive to save space on system drive
os.environ["HUGGINGFACE_HUB_CACHE"] = "/media/theww/AI/Models/HF"
os.environ["HF_HOME"] = "/media/theww/AI/Models/HF"

from qwen_tts import Qwen3TTSModel

# Default paths
PROJECT_ROOT = "/media/theww/AI/Projects/Agentic_Workflows/Bella/Bella"
DEFAULT_REFERENCE_VOICE = os.path.join(PROJECT_ROOT, "src/audio/clone_files/her_clone_short_15s_24k.wav")
DEFAULT_REFERENCE_TEXT_FILE = os.path.join(PROJECT_ROOT, "src/audio/clone_files/Bella_transcript.txt")

# Set up basic logger
logger = logging.getLogger("qwen_tts")
if not logger.hasHandlers():
    logging.basicConfig(level=logging.INFO)

def check_cuda_availability():
    """Check if CUDA is actually available."""
    if not torch.cuda.is_available():
        return False, "cpu"
    return True, "cuda"

def load_reference_text(filepath):
    """Load the transcript for the reference voice clone."""
    try:
        if os.path.exists(filepath):
            with open(filepath, 'r', encoding='utf-8') as f:
                return f.read().strip()
        else:
            logger.warning(f"Reference text file not found: {filepath}")
            return "Hello, this is a fallback reference text."
    except Exception as e:
        logger.error(f"Error reading reference text: {e}")
        return "Hello, this is a fallback reference text."

class QwenTTSWrapper:
    """Wrapper for Qwen3-TTS with PulseAudio/PipeWire audio output."""

    def __init__(
        self,
        audio_prompt_path: str = DEFAULT_REFERENCE_VOICE,
        audio_prompt_text_path: str = DEFAULT_REFERENCE_TEXT_FILE,
        model_id: str = "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        sink_name: str = None,
        device: str = None,
    ):
        """Initialize Qwen3 TTS engine.
        
        Args:
            audio_prompt_path (str): Path to reference audio for voice cloning.
            audio_prompt_text_path (str): Path to reference text transcript (required by Qwen3-TTS).
            model_id (str): Hugging Face model ID. Defaults to 0.6B-Base for fast inference.
            sink_name (str, optional): Name of PulseAudio sink to use.
            device (str, optional): Device to use for inference.
        """
        logger.info("Initializing Qwen3 TTS...")

        if device is not None:
            self.device = device
        else:
            _, self.device = check_cuda_availability()
            
        try:
            self.model = Qwen3TTSModel.from_pretrained(
                model_id,
                device_map=self.device, # Or device_map="cuda:0"
                dtype=torch.bfloat16,
                attn_implementation="flash_attention_2",
            )
            logger.info(f"Qwen3-TTS loaded on {self.device} with FlashAttention 2")
        except Exception as e:
            logger.error(f"Failed to load Qwen3-TTS: {e}")
            raise

        self.audio_prompt_path = audio_prompt_path
        self.audio_prompt_text = load_reference_text(audio_prompt_text_path)
        self.sink_name = sink_name
        self.is_stopped = False
        
        # Pre-calculate conditionals (prompt vectors) for the default voice
        try:
            logger.info(f"Pre-calculating conditionals for reference voice: {self.audio_prompt_path}")
            self.voice_clone_prompt = self.model.create_voice_clone_prompt(
                ref_audio=self.audio_prompt_path,
                ref_text=self.audio_prompt_text,
            )
        except Exception as e:
            logger.warning(f"Failed to pre-calculate conditionals: {e}")
            self.voice_clone_prompt = None

        self._playback_queue = asyncio.Queue()
        self._current_process = None
        self._playback_worker_task = asyncio.create_task(self._playback_worker())

        if not self.sink_name:
            try:
                result = subprocess.run(['pactl', 'get-default-sink'], capture_output=True, text=True, check=True)
                self.sink_name = result.stdout.strip()
                logger.info(f"Using default audio sink: {self.sink_name}")
            except Exception as e:
                logger.debug(f"Could not get default audio sink: {e}")

    async def _playback_worker(self):
        """Background worker that plays audio files sequentially from the queue."""
        try:
            while True:
                temp_file_path = await self._playback_queue.get()
                
                try:
                    if self.is_stopped:
                        try: os.unlink(temp_file_path)
                        except: pass
                        continue

                    cmd = ['paplay']
                    if self.sink_name:
                        cmd.extend(['--device', self.sink_name])
                    cmd.append(temp_file_path)

                    self._current_process = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE
                    )
                    
                    try:
                        await self._current_process.wait()
                    finally:
                        self._current_process = None

                    try: os.unlink(temp_file_path)
                    except: pass
                    
                finally:
                    self._playback_queue.task_done()
        except asyncio.CancelledError:
            if self._current_process:
                try:
                    if self._current_process.returncode is None:
                        self._current_process.kill()
                        await self._current_process.wait()
                except: pass
                self._current_process = None
            while not self._playback_queue.empty():
                try:
                    p = self._playback_queue.get_nowait()
                    if p: os.unlink(p)
                    self._playback_queue.task_done()
                except: break
        except Exception as e:
            logger.error(f"Error in playback worker: {e}")

    async def wait_until_done(self):
        """Wait until all queued audio has finished playing."""
        await self._playback_queue.join()

    async def shutdown(self):
        """Properly shutdown the TTS engine and cleanup resources."""
        self.stop()
        if self._playback_worker_task:
            self._playback_worker_task.cancel()
            try:
                await self._playback_worker_task
            except (asyncio.CancelledError, Exception):
                pass
            self._playback_worker_task = None
        
        if self._current_process:
            try:
                if self._current_process.returncode is None:
                    self._current_process.kill()
                    await asyncio.wait_for(self._current_process.wait(), timeout=1.0)
            except:
                pass
            self._current_process = None

    def stop(self):
        """Stop any ongoing generation and audio playback."""
        self.is_stopped = True
        
        if self._current_process:
            try:
                self._current_process.terminate()
            except:
                pass

        while not self._playback_queue.empty():
            try:
                path = self._playback_queue.get_nowait()
                if path:
                    try: os.unlink(path)
                    except: pass
                self._playback_queue.task_done()
            except:
                break

    async def generate_speech(self, text: str, voice_clone_prompt=None, stream: bool = True, language: str = "English", **kwargs) -> None:
        """Generate and play speech from text.
        
        Args:
            text (str): Text to convert to speech.
            voice_clone_prompt (dict, optional): Custom prompt. If None, uses default.
            stream (bool): If True, splits text into sentences and generates/plays them sequentially.
            language (str): The language to generate (e.g., "English", "Chinese").
        """
        if not text:
            return

        self.is_stopped = False
        prompt = voice_clone_prompt if voice_clone_prompt is not None else self.voice_clone_prompt
        
        if stream and ('.' in text or '!' in text or '?' in text or '\n' in text):
            # Same aggressive sentence splitting mechanism as Chatterbox
            segments = re.split(r'((?<!\.)\.(?!\.)|[\!\?\n]+)', text)
            chunks = []
            
            for i in range(0, len(segments)-1, 2):
                chunk = (segments[i] + segments[i+1]).strip()
                if chunk:
                    chunks.append(chunk)
            
            if len(segments) % 2 != 0 and segments[-1].strip():
                chunks.append(segments[-1].strip())

            for chunk in chunks:
                if self.is_stopped: break
                await self._generate_and_buffer(chunk, prompt, language, **kwargs)
        else:
            await self._generate_and_buffer(text, prompt, language, **kwargs)

    async def _generate_and_buffer(self, text: str, prompt, language: str, **kwargs) -> None:
        """Internal helper for generation. Buffers result to the playback queue."""
        try:
            # Qwen3-TTS expects generation blocking call to happen. 
            # We can run it in a thread executor so it doesn't block the async event loop.
            loop = asyncio.get_running_loop()
            
            def sync_generate():
                return self.model.generate_voice_clone(
                    text=text,
                    language=language,
                    voice_clone_prompt=prompt,
                    **kwargs
                )
            
            wavs, sr = await loop.run_in_executor(None, sync_generate)
            
            if self.is_stopped:
                return
                
            # Usually only one output is returned for a single sentence
            wav = wavs[0]
            
            fd, temp_path = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            sf.write(temp_path, wav, sr)

            if not self.is_stopped:
                await self._playback_queue.put(temp_path)
            else:
                os.unlink(temp_path)

        except Exception as e:
            logger.error(f"Error generating speech using Qwen3-TTS: {e}")
