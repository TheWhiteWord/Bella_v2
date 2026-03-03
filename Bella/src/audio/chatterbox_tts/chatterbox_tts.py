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
import time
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

                    # Provide continuous playback by feeding a persistent 'pacat' stream
                    # instead of launching 'paplay' from scratch for every single chunk.
                    if self._current_process is None or self._current_process.returncode is not None:
                        cmd = ['pacat', '--format=s16le', f'--rate={self.sample_rate}', '--channels=1']
                        if self.sink_name:
                            cmd.extend(['--device', self.sink_name])
                            
                        self._current_process = await asyncio.create_subprocess_exec(
                            *cmd,
                            stdin=asyncio.subprocess.PIPE,
                            stdout=asyncio.subprocess.DEVNULL,
                            stderr=asyncio.subprocess.DEVNULL
                        )

                    # Read raw frames from the temporary wav and pipe to pacat
                    with wave.open(temp_file_path, 'rb') as wf:
                        num_frames = wf.getnframes()
                        
                        frames = wf.readframes(num_frames)
                        if frames and self._current_process and self._current_process.stdin:
                            try:
                                self._current_process.stdin.write(frames)
                                await self._current_process.stdin.drain()
                                    
                            except (BrokenPipeError, ConnectionResetError):
                                # If pacat died, we'll re-init it on the next loop
                                pass

                    try: os.unlink(temp_file_path)
                    except: pass
                    
                finally:
                    self._playback_queue.task_done()
        except asyncio.CancelledError:
            # Handle worker shutdown
            if self._current_process:
                try:
                    if self._current_process.returncode is None:
                        if self._current_process.stdin:
                            self._current_process.stdin.close()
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
        # Wait for all chunks to be processed and piped to `pacat`
        await self._playback_queue.join()
        
        # We need a small, deterministic pause for the OS to flush its pipe buffer to the speakers.
        # Calculating math dynamically drifted too far. 0.5s is the standard safely padded decay.
        await asyncio.sleep(1.0)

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
                if self._current_process.stdin:
                    self._current_process.stdin.close()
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
                             temperature: float = 0.7, stream: bool = True) -> None:
        """Generate and play speech from text.
        
        Args:
            text (str): Text to convert to speech.
            audio_prompt_path (str, optional): Path to reference audio. If None, uses default.
            temperature (float): Controls vocal variety (0.1-1.0).
            stream (bool): If True, splits text into sentences and generates/plays them sequentially
                           to reduce first-word latency.
        """
        if not text:
            return

        self.is_stopped = False
        prompt_path = audio_prompt_path or self.audio_prompt_path
        
        if stream and ('.' in text or '!' in text or '?' in text or '\n' in text):
            # Using a simpler regex that preserves all characters including brackets for [laughter]
            # It explicitly splits on sentence boundaries but keeps the boundary character.
            import re
            
            # Split the text on punctuation but keep the punctuation attached to the preceding text
            parts = re.split(r'([.!?\n]+)', text)
            
            raw_segments = []
            for i in range(0, len(parts)-1, 2):
                chunk = parts[i] + parts[i+1]
                if chunk.strip():
                    raw_segments.append(chunk.strip())
            
            # Catch the last piece if it doesn't end with punctuation
            if len(parts) % 2 != 0 and parts[-1].strip():
                raw_segments.append(parts[-1].strip())
            
            MIN_CHUNK_LENGTH = 35 # Ideal length for natural prosody
            chunks = []
            current_buffer = ""
            
            for segment in raw_segments:
                # Append segment to current buffer
                if current_buffer:
                    current_buffer += " " + segment
                else:
                    current_buffer = segment
                
                # Check if buffer has reached sufficient length to be sent to TTS
                if len(current_buffer) >= MIN_CHUNK_LENGTH:
                    chunks.append(current_buffer)
                    current_buffer = ""
            
            # Catch any remaining text in the buffer that didn't hit the threshold length
            if current_buffer:
                chunks.append(current_buffer)

            for chunk in chunks:
                if self.is_stopped: break
                await self._generate_and_buffer(chunk, prompt_path, temperature)
        else:
            await self._generate_and_buffer(text, prompt_path, temperature)

    async def _generate_and_buffer(self, text: str, prompt_path: str, temperature: float) -> None:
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
                temperature=temperature
            )
            
            if self.is_stopped:
                return

            # Save to temporary file and put in queue. Save as 16-bit PCM for pacat.
            temp_wav = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            
            # Using torchaudio to save directly to PCM standard 16-bit
            # This ensures that `pacat` correctly receives s16le bytes.
            await asyncio.to_thread(
                ta.save, 
                temp_wav.name, 
                wav.cpu(), 
                self.sample_rate, 
                encoding="PCM_S", 
                bits_per_sample=16
            )
            temp_wav.close()
            
            await self._playback_queue.put(temp_wav.name)
                
            # DO NOT call torch.cuda.empty_cache() here as it causes massive alloc slow-downs
            # and breaks smooth sequential streaming of chunks
                
        except Exception as e:
            logger.error(f"Error in speech generation chunk: {e}")
