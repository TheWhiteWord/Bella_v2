"""
Buffered Audio Recorder module with voice activity detection and pre-buffering.
Provides high-quality audio capture with smooth transitions and proper silence handling.
Uses PipeWire/PulseAudio for audio input (NOT PortAudio).
Now fully Asynchronous/Non-blocking.

This module's sole responsibility is to record good audio and ensure voice detection and silence detection.
The AudioSessionManager handles the session management and gap detection between clips.
"""
import numpy as np
import wave
from collections import deque
from datetime import datetime
import os
import time
import traceback
import asyncio
import tempfile
import sys
import webrtcvad
import subprocess

from .tracer import tracer

# Continuous silence after which the "user is speaking" trace signal
# releases (the UI gates its LISTENING look on these events).  Word gaps
# are shorter; the EOU candidate pacing starts at 0.4 s.
USER_SPEECH_RELEASE_S = 0.5


def _normalize_int16(audio):
    """Zero-mean, peak-scaled int16 — the clip-save normalization."""
    audio_float = audio.astype(np.float32)
    audio_float = audio_float - np.mean(audio_float)
    max_val = np.max(np.abs(audio_float))
    if max_val > 0:
        # Scale to 90% of max Int16 range
        audio_float = (audio_float / max_val) * 32767.0 * 0.9
    return audio_float.astype(np.int16)


class BufferedRecorder:
    def __init__(self):
        # Audio settings optimized for WebRTC VAD
        self.sample_rate = 16000
        self.channels = 1
        self.dtype = np.int16
        # WebRTC VAD accepts 10, 20, or 30 ms frames.
        # At 16000 Hz, 30 ms = 480 frames. Since 1 frame is 2 bytes (16-bit mono), that's 960 bytes.
        self.frame_duration_ms = 30
        self.block_size = int(self.sample_rate * (self.frame_duration_ms / 1000.0))
        
        # Pre-buffer and timing settings
        self.pre_buffer_seconds = 2.0
        self.fade_duration = 0.1
        
        # WebRTC VAD instance (aggressiveness mode from 0 to 3)
        self.vad = webrtcvad.Vad(3)
        
        # Voice detection settings
        self.min_valid_frames = 5
        self.valid_frame_count = 0
        
        # State management
        self.should_stop = False
        self.is_recording = False
        self.voice_detected = False
        self._user_speech_emitted = False   # last user_speech trace value
        self._monitor_silence_start = None  # monitor-mode release hold clock
        self.last_debug_time = time.time()
        self.debug_interval = 0.5
        
        # Silence detection settings. Seconds of silence after speech that
        # end a turn (configurable via BELLA_TURN_SILENCE).
        self.silence_timeout = float(os.getenv("BELLA_TURN_SILENCE", "1.5"))
        self.silence_start_time = None

        # Turn-end decider hook (stage 2, BELLA_EOU): when attached, the
        # COMMIT decision is delegated to it at silence candidates and
        # the fixed timeout above is suspended until/unless the decider
        # fails (fallback) or the flag is OFF (never attached). None =
        # byte-for-byte today's fixed-timer behavior.
        self.turn_end_decider = None
        # Candidate at 0.4 s of silence, then every further 0.4 s while
        # the decider holds (PH2-measured; spike-c-evaluation.md).
        self.eou_candidate_delay = 0.4
        self.eou_tail_seconds = 8.0
        self._eou_candidate = False
        self._eou_polls_done = 0
        self._eou_fallback = False

        # Monitor mode (stage 1, BELLA_BARGE_IN): keep capturing while
        # Bella thinks/speaks, suppress the turn pipeline — the
        # interrupt detector owns interpretation of the windows.
        self.monitor_mode = False
        # 8 s (was 5): the monitor window bounds the HEAD of an
        # interrupting utterance at trigger time; live clips measured
        # 2.5-4.4 s with the user still speaking (session 4), so the
        # old bound clipped real utterances.
        self.monitor_buffer_seconds = 8.0
        # Salvage span when VAD misses the speech the detector fired on
        # (live test 2); STT judges the promoted audio.
        self.fallback_promote_seconds = 2.5
        # Speech boundary tracking: clips are trimmed to the detected speech
        # (plus padding below) before being sent to STT, so leading silence
        # and the end-of-turn gap are not transcribed.
        self.pre_roll_frames = int(0.5 / (self.frame_duration_ms / 1000.0))
        self.post_roll_frames = int(0.3 / (self.frame_duration_ms / 1000.0))
        self.speech_start_idx = None
        self.last_voice_idx = None
        
        # Buffer settings
        self.recording_buffer = []
        
        # Recording process
        self.recording_process = None
        self.temp_file = None
        
        # Last recording tracking
        self.last_recording = None
        self.debug_mode = False
        self.debug_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "debug",
            "audio files"
        )
        self._processing_task = None

    async def start_recording(self):
        """Start recording with pre-buffer content and smooth transition."""
        if self.is_recording:
            await self.stop_recording()
            
        self.is_recording = True
        self.should_stop = False
        self.voice_detected = False
        self._emit_user_speech(False)
        self.recording_buffer = []
        self.valid_frame_count = 0
        self.silence_start_time = None
        self._eou_candidate = False
        self._eou_polls_done = 0
        self._eou_fallback = False

        cmd = [
            'parec',
            '--format=s16le',
            '--rate', str(self.sample_rate),
            '--channels', '1',
            '--latency-msec=30',
            '--process-time-msec=30'
        ]
        
        try:
            # Start process asynchronously
            self.recording_process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            # Start processing task
            self._processing_task = asyncio.create_task(self._process_audio_stream())
            
        except Exception as e:
            print(f"\nError starting recording: {e}")
            await self.stop_recording()

    async def _process_audio_stream(self):
        """Process the audio stream from parec asynchronously."""
        buffer_size = self.block_size * 2  # 2 bytes per int16 sample
        
        try:
            residual = b""
            while self.is_recording and not self.should_stop:
                if not self.recording_process or not self.recording_process.stdout:
                    break

                # Non-blocking read - use read for maximum responsiveness
                try:
                    data = await self.recording_process.stdout.read(buffer_size * 4) # Read some chunks
                except (asyncio.IncompleteReadError, Exception):
                    break
                    
                if not data:
                    break
                
                # We need chunks of exactly `buffer_size` bytes to give to VAD
                buffer = residual + data
                while len(buffer) >= buffer_size:
                    chunk = buffer[:buffer_size]
                    buffer = buffer[buffer_size:]
                    self._process_audio_chunk(chunk)
                
                residual = buffer

                # Turn-end candidate: the decider owns the commit while
                # healthy. Awaited here — frame reads simply pause for
                # the decision's duration (a slow decision is a no-op
                # for that poll; never a queue of pending decisions).
                if self._eou_candidate and not self.should_stop:
                    self._eou_candidate = False
                    await self._decide_turn_end()

                # Check control flag
                if self.should_stop:
                    break
    
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"\nError processing audio stream: {e}")
            traceback.print_exc()
        finally:
            # Cleanup when loop ends
            if self.voice_detected and self.is_recording:
                # Trigger stop which handles saving
                await self.stop_recording()

    def _emit_user_speech(self, active: bool) -> None:
        """Trace the VAD speech signal for the UI (only on change).

        The visualizer gates its LISTENING look on these events: they fire
        when the recorder's own VAD detects speech (after its debounce) and
        release after USER_SPEECH_RELEASE_S of continuous silence.
        """
        if active != self._user_speech_emitted:
            self._user_speech_emitted = active
            tracer.event("user_speech", active=active)

    def _process_audio_chunk(self, audio_bytes):
        """Process a chunk of audio data with WebRTC VAD."""
        if len(audio_bytes) == 0:
            return
            
        try:
            is_voice = self.vad.is_speech(audio_bytes, self.sample_rate)
        except Exception as e:
            # If the frame size or sample rate is mismatched
            is_voice = False

        audio_chunk = np.frombuffer(audio_bytes, dtype=np.int16)
        
        # Calculate energy for debug visuals
        frame_energy = float(np.sqrt(np.mean(audio_chunk.astype(float)**2))) / 32768.0
        
        # Debounced debug output
        current_time = time.time()
        if current_time - self.last_debug_time >= self.debug_interval:
            energy_level = "█" * int(min(frame_energy * 100, 20))
            voice_status = "VOICE" if is_voice else "silence"
            
            # Show silence timer if tracking
            silence_info = ""
            if self.voice_detected and self.silence_start_time:
                 silence_duration = current_time - self.silence_start_time
                 silence_info = f" | Silence: {silence_duration:.1f}s/{self.silence_timeout}s"
            
            # Use sys.stdout.write to prevent excessive buffering/newlines
            sys.stdout.write(f"\rEnergy: {energy_level} ({frame_energy:.4f}) | Status: {voice_status}{silence_info} | {'🎤' if self.is_recording else '·'}")
            sys.stdout.flush()
            self.last_debug_time = current_time

        if self.monitor_mode:
            # Monitor mode (stage 1): capture + speech boundaries only.
            # No debounce->turn pipeline, no silence timeout, no EOU
            # candidates — the interrupt detector owns interpretation.
            if self.is_recording:
                self.recording_buffer.append(audio_chunk)
                if is_voice:
                    if self.speech_start_idx is None:
                        self.speech_start_idx = max(
                            0, len(self.recording_buffer) - 1 - self.pre_roll_frames
                        )
                    self.last_voice_idx = len(self.recording_buffer) - 1
                    # The UI gate also covers promoted barge-in turns (engine
                    # state LISTENING while still in monitor mode), so the
                    # speech signal must fire here too.  Frame-level VAD, but
                    # the release hold below absorbs word gaps.
                    self._monitor_silence_start = None
                    self._emit_user_speech(True)
                elif self._user_speech_emitted:
                    if self._monitor_silence_start is None:
                        self._monitor_silence_start = time.time()
                    elif (time.time() - self._monitor_silence_start
                          >= USER_SPEECH_RELEASE_S):
                        self._emit_user_speech(False)
                        self._monitor_silence_start = None
                self._trim_monitor_buffer()
            return

        if is_voice:
            if self.speech_start_idx is None:
                self.speech_start_idx = max(0, len(self.recording_buffer) - self.pre_roll_frames)
            self.valid_frame_count += 1
            # Adjust min valid frames dynamically because chunks are smaller now (30ms vs 90ms before)
            # 10 frames = 300ms of solid speech
            if self.valid_frame_count >= (max(self.min_valid_frames, 10)):
                if not self.voice_detected:
                    self.voice_detected = True
                    if self.debug_mode:
                        print("\nVoice detected!")
                # Re-emit on every debounced voice stretch, not only on the
                # first flip: after a mid-turn release the UI gate must
                # re-open when speech resumes.  The helper no-ops while the
                # emitted value is unchanged.
                self._emit_user_speech(True)

                # Reset silence tracking
                self.silence_start_time = None
                self._eou_candidate = False
                self._eou_polls_done = 0
                
        else:
            self.valid_frame_count = 0
            if self.voice_detected:
                # Start tracking silence if not already
                if self.silence_start_time is None:
                    self.silence_start_time = time.time()
                    # New silence stretch: candidate pacing restarts.
                    self._eou_polls_done = 0

                silence = time.time() - self.silence_start_time
                if silence >= USER_SPEECH_RELEASE_S:
                    self._emit_user_speech(False)
                if self._eou_decider_active():
                    # Raise a candidate at the first 0.4 s of silence
                    # and every further 0.4 s while the decider holds;
                    # the stream loop consumes it and awaits the decider.
                    # The fixed timeout is suspended while the decider is
                    # healthy — its hold/force judgment replaces it.
                    if silence >= (self._eou_polls_done + 1) * self.eou_candidate_delay:
                        self._eou_candidate = True
                elif silence >= self.silence_timeout:
                    if self.debug_mode:
                        print("\nSilence timeout reached, stopping recording...")
                    self._commit_turn("timer")
        
        if self.is_recording:
            self.recording_buffer.append(audio_chunk)
            if is_voice:
                self.last_voice_idx = len(self.recording_buffer) - 1

    def enter_monitor_mode(self) -> None:
        """Switch to monitor mode (stage 1, BELLA_BARGE_IN): keep the
        capture alive, suppress the turn pipeline. The buffer starts
        fresh so pre-turn speech cannot leak into an interrupt clip.
        The parec process and processing task keep running; if the
        recorder is not recording, the caller starts it first.
        """
        self.monitor_mode = True
        self.should_stop = False
        self.voice_detected = False
        self._emit_user_speech(False)
        self._monitor_silence_start = None
        self.valid_frame_count = 0
        self.silence_start_time = None
        self.speech_start_idx = None
        self.last_voice_idx = None
        self.recording_buffer = []
        self._eou_candidate = False
        self._eou_polls_done = 0
        self._eou_fallback = False

    def _trim_monitor_buffer(self) -> None:
        """Bound the monitor buffer to monitor_buffer_seconds, keeping
        the speech-boundary indices pointing at the same frames."""
        max_frames = int(
            self.monitor_buffer_seconds / (self.frame_duration_ms / 1000.0)
        )
        if len(self.recording_buffer) <= max_frames:
            return
        drop = len(self.recording_buffer) - max_frames
        del self.recording_buffer[:drop]
        if self.speech_start_idx is not None:
            self.speech_start_idx = max(0, self.speech_start_idx - drop)
        if self.last_voice_idx is not None:
            self.last_voice_idx = max(0, self.last_voice_idx - drop)

    def snapshot(self, seconds: float):
        """The last `seconds` of the buffer as one int16 array."""
        frames = int(seconds * self.sample_rate / self.block_size)
        parts = self.recording_buffer[-frames:]
        if not parts:
            return np.zeros(0, dtype=np.int16)
        return np.concatenate(parts)

    def harvest_interrupt_clip(self):
        """Exit monitor mode and return the interrupting speech.

        Trims the monitor buffer to the detected speech (same pre/post
        roll as the normal clip path) and writes a normalized WAV.
        The CALLER owns the file (deletes it after use) — deliberately
        not `last_recording`, which session resets wipe. Returns None
        when no speech was detected during monitoring. State is fully
        reset either way.
        """
        self.monitor_mode = False
        if self.speech_start_idx is None or self.last_voice_idx is None:
            self.reset_state()
            return None

        frames = self.recording_buffer
        start = max(0, self.speech_start_idx)
        end = min(len(frames), self.last_voice_idx + 1 + self.post_roll_frames)
        audio = np.concatenate(frames[start:end]) if frames[start:end] else \
            np.zeros(0, dtype=np.int16)
        self.reset_state()
        if audio.size == 0:
            return None

        audio_int16 = _normalize_int16(audio)
        temp_file = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
        with wave.open(temp_file.name, 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio_int16.tobytes())
        tracer.event("interrupt.clip",
                     seconds=round(audio.size / self.sample_rate, 2))
        return temp_file.name

    def promote_monitor_to_recording(self) -> bool:
        """Exit monitor mode INTO the recording state (stage 1
        interrupt routing): the monitored speech becomes the
        in-progress turn.

        The detector fires ~1.0-1.5 s after speech onset — MID-utterance,
        not at its end (live session 4: the harvest-at-trigger split
        "could you tell me a short story about a cat" into two
        fragment turns, answered separately). Instead of harvesting at
        the trigger, the turn stays live: silence tracking is armed from
        the last monitored voice frame and the normal listening path —
        EOU candidates, decider, force ceiling, trimming — commits the
        turn when the utterance has actually finished.

        Live test 2 found the VAD seam: webrtcvad can miss the very
        speech the detector fired on (a soft stop line over playback —
        Jev read p 0.81/0.60 on the rolling windows, VAD flagged
        nothing), which silently dropped the interrupting utterance.
        Promote is always called right AFTER a detector fire, so the
        fire is itself evidence of speech: when VAD boundaries are
        missing, the last FALLBACK_PROMOTE_SECONDS of the monitor
        buffer are promoted instead and STT judges the audio (empty
        transcription self-heals into a no-op turn).

        Returns True when a region was promoted; False only when the
        recorder is dead or the buffer is empty (nothing to salvage).
        """
        self.monitor_mode = False
        if not self.is_recording or not self.recording_buffer:
            self.reset_state()
            return False

        if self.speech_start_idx is None or self.last_voice_idx is None:
            # VAD missed the speech the detector fired on: salvage the
            # recent window; STT decides whether it carries a turn.
            fallback = int(
                self.fallback_promote_seconds
                / (self.frame_duration_ms / 1000.0)
            )
            self.speech_start_idx = max(
                0, len(self.recording_buffer) - fallback
            )
            self.last_voice_idx = len(self.recording_buffer) - 1
            boundaries = "fallback"
        else:
            boundaries = "vad"

        self.voice_detected = True
        self.valid_frame_count = 0
        self._eou_candidate = False
        self._eou_polls_done = 0
        self._eou_fallback = False
        frames_since_voice = (len(self.recording_buffer) - 1
                              - self.last_voice_idx)
        silent_s = frames_since_voice * (self.frame_duration_ms / 1000.0)
        if silent_s > 0.0:
            # Speech already ended: the silence clock starts at the last
            # voice frame, so candidate pacing and the force ceiling see
            # the true elapsed silence, not promote-time.
            self.silence_start_time = time.time() - silent_s
        else:
            # Speech ongoing: armed by the normal path on the first
            # silent frame after the user stops.
            self.silence_start_time = None
        tracer.event("interrupt.promote",
                     silent_s=round(silent_s, 2),
                     boundaries=boundaries)
        return True

    def _eou_decider_active(self) -> bool:
        """True while the decider owns turn commits (attached, not failed)."""
        return self.turn_end_decider is not None and not self._eou_fallback

    def _tail_snapshot(self):
        """The last eou_tail_seconds of the buffer as one int16 array."""
        return self.snapshot(self.eou_tail_seconds)

    def _commit_turn(self, source: str) -> None:
        """End the turn from the listening path (timer or decider).

        External should_stop (loop turn transitions, shutdown) does NOT
        go through here: turn.commit marks listening-path commits only.
        """
        silence_ms = 0.0
        if self.silence_start_time is not None:
            silence_ms = round((time.time() - self.silence_start_time) * 1000)
        tracer.event("turn.commit", source=source, silence_ms=silence_ms)
        self.should_stop = True

    async def _decide_turn_end(self):
        """Await the turn-end decider on one candidate (decider attached).

        One failure (unreachable, timeout, bad schema) switches this
        turn to the fixed timer: candidate state clears, the timeout
        check re-arms, the commit traces source="timer". No retry
        storms — the next turn starts fresh.
        """
        silence_s = 0.0
        if self.silence_start_time is not None:
            silence_s = time.time() - self.silence_start_time
        self._eou_polls_done += 1
        tail = self._tail_snapshot()
        try:
            decision = await self.turn_end_decider.should_commit(tail, silence_s)
        except Exception as e:
            self._eou_fallback = True
            self._eou_candidate = False
            tracer.event("eou.fallback", error=repr(e)[:120])
            return
        if decision.commit:
            self._commit_turn(decision.source)

    async def stop_recording(self):
        """Stop recording and save the audio asynchronously."""
        if not self.is_recording:
            return None
            
        self.is_recording = False # Prevent re-entry
        self._emit_user_speech(False)
        
        try:
            # Cancel the processing task if it's running (and if we're not inside it)
            if self._processing_task and not self._processing_task.done():
                curr_task = asyncio.current_task()
                if curr_task != self._processing_task:
                    self._processing_task.cancel()
                    try:
                        await self._processing_task
                    except asyncio.CancelledError:
                        pass
            
            # Kill process
            if self.recording_process:
                try:
                    # Explicitly close pipes to avoid transport errors during loop closure
                    if self.recording_process.stdout:
                        try:
                            self.recording_process.stdout.feed_eof()
                        except:
                            pass
                    
                    if self.recording_process.returncode is None:
                        self.recording_process.terminate()
                        try:
                            await asyncio.wait_for(self.recording_process.wait(), timeout=1.5)
                        except asyncio.TimeoutError:
                            self.recording_process.kill()
                            await self.recording_process.wait()
                except (ProcessLookupError, AttributeError):
                    pass
                self.recording_process = None

            # Save Audio logic (Sync CPU intensive work run in executor to avoid blocking loop)
            if self.recording_buffer and self.voice_detected:
               loop = asyncio.get_running_loop()
               return await loop.run_in_executor(None, self._save_audio_file)
            else:
                 if self.debug_mode:
                     print("\nNo valid audio recorded (no voice or empty buffer).")
                 self.reset_state()
                 return None

        except Exception as e:
            print(f"\nError stopping recording: {e}")
            self.reset_state()
            return None

    def _save_audio_file(self):
        """Internal synchronous method to save audio file, running in executor."""
        try:
            captured_frames = len(self.recording_buffer)
            frames = self.recording_buffer
            if self.speech_start_idx is not None and self.last_voice_idx is not None:
                start = max(0, self.speech_start_idx)
                end = min(captured_frames, self.last_voice_idx + 1 + self.post_roll_frames)
                frames = frames[start:end]
            audio = np.concatenate(frames)
            duration = len(audio) / self.sample_rate
            tracer.event("recorder.clip",
                         seconds=round(duration, 2),
                         captured=round(captured_frames * self.frame_duration_ms / 1000.0, 2))
            
            if duration < 0.1:
                print("Recording too short.")
                self.reset_state()
                return None
                
            # Normalize Int16 audio for consistent volume
            audio_int16 = _normalize_int16(audio)
            
            # Save Temp
            temp_file = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            filename = temp_file.name
            self.temp_file = temp_file
            
            with wave.open(filename, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                wf.writeframes(audio_int16.tobytes())
                
            # Debug Copy
            if self.debug_mode:
                self._save_debug_copy(audio_int16)
                print(f"\nRecorded {duration:.1f}s. Saved to {filename}")

            self.last_recording = filename
            self.reset_state(preserve_temp=True)
            return filename
            
        except Exception as e:
            print(f"\nError saving audio file: {e}")
            traceback.print_exc()
            self.reset_state()
            return None

    def _save_debug_copy(self, audio_data):
        try:
            os.makedirs(self.debug_dir, exist_ok=True)
            debug_path = os.path.join(
                self.debug_dir,
                f"recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"
            )
            with wave.open(debug_path, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.sample_rate)
                wf.writeframes(audio_data.tobytes())
        except:
            pass

    def reset_state(self, preserve_temp=False):
        """Reset state variables."""
        self.is_recording = False
        self.voice_detected = False
        self._emit_user_speech(False)
        self.valid_frame_count = 0
        self.silence_start_time = None
        self.should_stop = False
        self.recording_buffer = []  # Clear buffer
        self.speech_start_idx = None
        self.last_voice_idx = None
        self._eou_candidate = False
        self._eou_polls_done = 0
        self._eou_fallback = False
        self.monitor_mode = False

        # Clean temp
        if not preserve_temp and self.temp_file:
            try:
                os.unlink(self.temp_file.name)
            except:
                pass
            self.temp_file = None
            self.last_recording = None

    def initialize_audio_settings(self, device_info=None):
        """Initialize calculated audio settings."""
        self.frames_per_second = self.sample_rate / self.block_size
        
        if self.debug_mode:
            print(f"\nAudio Settings:")
            print(f"Sample Rate: {self.sample_rate}")
            print(f"Block Size: {self.block_size}")
            print(f"WebRTC VAD Aggressiveness: 3")
            print(f"Silence Timeout: {self.silence_timeout}s")

async def create_audio_stream(recorder, device_id=None):
    """Helper to start recording stream asynchronously."""
    # Note: device_id arg kept for API compatibility, but we rely on default or internal selection
    recorder.initialize_audio_settings()
    await recorder.start_recording()
    return None

async def record_audio(output_dir=None, device_id=None, debug=False):
    """Standalone async recording function for testing."""
    recorder = BufferedRecorder()
    recorder.debug_mode = debug
    
    try:
        await create_audio_stream(recorder, device_id)
        if debug:
            print("\n🎤 Ready! Speak...")
        
        while not recorder.should_stop:
            await asyncio.sleep(0.1)
            
        return await recorder.stop_recording()
        
    except Exception as e:
        print(f"\nError: {e}")
        return None

if __name__ == "__main__":
    try:
        asyncio.run(record_audio(debug=True))
    except KeyboardInterrupt:
        print("\nStopped.")