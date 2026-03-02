"""Chatterbox TTS wrapper for voice synthesis.

This module provides a wrapper around the Chatterbox-Turbo TTS model for real-time 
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
import torchaudio as ta

# Redirect Hugging Face cache to external drive to save space on system drive
# This must be set before importing chatterbox or any transformers-based models
os.environ["HUGGINGFACE_HUB_CACHE"] = "/media/theww/AI/Models/HF"
os.environ["HF_HOME"] = "/media/theww/AI/Models/HF"

from chatterbox.tts import ChatterboxTTS as ChatterboxTurboTTS

# Default paths
PROJECT_ROOT = "/media/theww/AI/Projects/Agentic_Workflows/Bella/Bella"
DEFAULT_REFERENCE_VOICE = os.path.join(PROJECT_ROOT, "src/audio/clone_files/her_clone_short_15s_24k.wav")

# Set up basic logger
logger = logging.getLogger("chatterbox_tts")
if not logger.hasHandlers():
    logging.basicConfig(level=logging.INFO)

def check_cuda_availability():
    """Check if CUDA is actually available."""
    if not torch.cuda.is_available():
        return False, "cpu"
    return True, "cuda"

class ChatterboxTTSWrapper:
    """Wrapper for Chatterbox-Turbo TTS with PipeWire audio output."""

    def __init__(
        self,
        audio_prompt_path: str = DEFAULT_REFERENCE_VOICE,
        sink_name: str = None,
        device: str = None,
    ):
        """Initialize Chatterbox TTS engine.
        
        Args:
            audio_prompt_path (str): Path to reference audio for voice cloning.
            sink_name (str, optional): Name of PulseAudio sink to use.
            device (str, optional): Device to use for inference.
        """
        logger.info("Initializing Chatterbox TTS...")

        if device is not None:
            self.device = device
        else:
            _, self.device = check_cuda_availability()
            
        try:
            self.model = ChatterboxTurboTTS.from_pretrained(device=self.device)
            logger.info(f"Chatterbox-Turbo (PyTorch) loaded on {self.device}")
        except Exception as e:
            logger.error(f"Failed to load Chatterbox: {e}")
            raise

        self.audio_prompt_path = audio_prompt_path
        self.sample_rate = self.model.sr
        self.sink_name = sink_name
        self.is_stopped = False
        
        # Pre-calculate conditionals for the default voice
        try:
            logger.info(f"Pre-calculating conditionals for reference voice: {self.audio_prompt_path}")
            # Ensure model has access to its own methods by calling directly
            self.model.prepare_conditionals(self.audio_prompt_path)
            # Second safety: Check if conds actually stuck
            if not hasattr(self.model, 'conds') or self.model.conds is None:
                logger.error("Conditionals failed to stick to model object!")
        except Exception as e:
            logger.warning(f"Failed to pre-calculate conditionals: {e}")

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
            # Handle worker shutdown
            if self._current_process:
                try:
                    if self._current_process.returncode is None:
                        self._current_process.kill()
                        # Crucial: Wait for the process to truly exit to clean up transport
                        await self._current_process.wait()
                except: pass
                self._current_process = None
            # Clean up any remaining files in the queue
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
        # Stop flag and kill current process via stop()
        self.stop()
        
        # Stop the worker task
        if self._playback_worker_task:
            self._playback_worker_task.cancel()
            try:
                await self._playback_worker_task
            except (asyncio.CancelledError, Exception):
                pass
            self._playback_worker_task = None
        
        # Final safety check for current process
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
        
        # Kill current playback if any
        if self._current_process:
            try:
                # Try terminate first
                self._current_process.terminate()
            except:
                pass
            # Worker will handle cleanup of _current_process variable

        # Clear the queue
        while not self._playback_queue.empty():
            try:
                path = self._playback_queue.get_nowait()
                if path:
                    try: os.unlink(path)
                    except: pass
                self._playback_queue.task_done()
            except:
                break

    async def generate_speech(self, text: str, audio_prompt_path: str = None, 
                             temperature: float = 0.7, exaggeration: float = 0.5,
                             cfg_weight: float = 0.5, stream: bool = True) -> None:
        """Generate and play speech from text.
        
        Args:
            text (str): Text to convert to speech.
            audio_prompt_path (str, optional): Path to reference audio. If None, uses default.
            temperature (float): Controls vocal variety (0.1-1.0).
            exaggeration (float): Controls emotional intensity (0.0-1.0+).
            cfg_weight (float): Controls speaker similarity and pacing (0.1-1.0).
            stream (bool): If True, splits text into sentences and generates/plays them sequentially
                           to reduce first-word latency.
        """
        if not text:
            return

        # Normalize Tags to supported vocabulary: [laughter] and [sigh]
        # Our vocab check confirms [laugh] is NOT a single token, but [laughter] IS.
        text = re.sub(r'\[laugh\]|/laugh|\[laughter\]|/laughter', '[laughter]', text, flags=re.IGNORECASE)
        text = re.sub(r'\[sigh\]|/sigh', '[sigh]', text, flags=re.IGNORECASE)

        # Programmatically remove any non-available tags that aren't in our supported set
        # This prevents Bella from reading things like "[smile]" or "[angry]" literally.
        supported_tags = {'laughter', 'sigh', 'whisper', 'gasp', 'clearthroat', 'cough', 'giggle', 'inhale', 'mumble', 'exhale'}
        
        def filter_tags(match):
            tag_content = match.group(1).lower().strip()
            if tag_content in supported_tags:
                return f"[{tag_content}]"
            return "" # Remove unsupported tag entirely
            
        text = re.sub(r'\[([^\]]+)\]', filter_tags, text)

        # WORKAROUND: Chatterbox library has a 'punc_norm' function that returns 
        # "You need to add some text for me to talk." if the input length is 0. 
        # If the text only contains a tag like [laughter], and nothing else, 
        # it might trigger this fallback or fail to produce audio.
        # We ensure there is always at least a tiny bit of "breathing room" 
        # or a space to keep the library happy.
        if text.strip() in [f"[{t}]" for t in supported_tags]:
            text = text.strip() + " " # Add an invisible space to bypass empty checks

        self.is_stopped = False
        prompt_path = audio_prompt_path or self.audio_prompt_path
        
        if stream and ('.' in text or '!' in text or '?' in text or '\n' in text):
            # Reverting back to more aggressive split-on-punctuation for better responsiveness.
            # We split as soon as a complete sentence unit is found to minimize first-word latency.
            segments = re.split(r'(\[laughter\]|\[sigh\]|[\.\!\?\n]+)', text)
            
            refined_chunks = []
            current_buffer = ""
            
            for seg in segments:
                if not seg: continue
                
                # If segment is punctuation OR a tag, it's a "closing" part for a chunk
                if re.match(r'^[\.\!\?\n\s]+$', seg) or seg in ['[laughter]', '[sigh]']:
                    current_buffer += seg
                    # If it ends in punctuation, we definitely want to ship the chunk for speed
                    if re.match(r'[\.\!\?\n]', seg):
                        if current_buffer.strip():
                            refined_chunks.append(current_buffer.strip())
                        current_buffer = ""
                else:
                    # It's actual text content.
                    current_buffer += seg
            
            # Flush remaining buffer
            if current_buffer.strip():
                refined_chunks.append(current_buffer.strip())

            for chunk in refined_chunks:
                if self.is_stopped: break
                await self._generate_and_buffer(chunk, prompt_path, temperature, exaggeration, cfg_weight)
        else:
            await self._generate_and_buffer(text, prompt_path, temperature, exaggeration, cfg_weight)

    async def _generate_and_buffer(self, text: str, prompt_path: str, temperature: float, 
                                      exaggeration: float, cfg_weight: float) -> None:
        """Internal helper for generation. Buffers result to the playback queue."""
        try:
            # Check if we need to prepare conditionals (only if prompt_path differs from default)
            # If prompt_path is None or matches self.audio_prompt_path, we rely on pre-calculated conds
            actual_prompt = None
            if prompt_path and prompt_path != self.audio_prompt_path:
                actual_prompt = prompt_path
            
            # DEBUG: Check if conditionals are actually loaded
            if actual_prompt is None and getattr(self.model, 'conds', None) is None:
                logger.info("Conditionals missing during generation, forcing preparation...")
                await asyncio.to_thread(self.model.prepare_conditionals, self.audio_prompt_path)

            # Generation (intensive part) - run in a thread to avoid blocking the event loop
            wav = await asyncio.to_thread(
                self.model.generate,
                text, 
                audio_prompt_path=actual_prompt,
                temperature=temperature,
                exaggeration=exaggeration,
                cfg_weight=cfg_weight
            )
            
            if self.is_stopped:
                return

            # Save to temporary file and put in queue
            temp_wav = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            # Also run saving in a thread as it involves I/O and CPU work
            await asyncio.to_thread(ta.save, temp_wav.name, wav.cpu(), self.sample_rate)
            temp_wav.close()
            
            await self._playback_queue.put(temp_wav.name)
                
            # Clear CUDA cache to free up memory
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                
        except Exception as e:
            logger.error(f"Error in speech generation chunk: {e}")
