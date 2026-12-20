"""Main application module for the voice assistant.

Bella is a realtime voice-chat client: it records speech, transcribes it via a
remote STT endpoint, generates responses via a remote chat endpoint and speaks
them via a remote TTS endpoint. All inference runs on external
OpenAI-compatible servers (configured in .env) — this process owns no models,
GPUs or model lifecycles.
"""
import subprocess
import shutil
import asyncio
import argparse
import logging
import time
from typing import AsyncIterator, Callable, List, Optional, Tuple
import os
import sys
import tempfile
import wave

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Add project root directory to Python path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "src")))

from src.ui import settings_store
from src.utility.audio_session_manager import AudioSessionManager
from src.utility.buffered_recorder import BufferedRecorder
from src.llm.chat_manager import generate_chat_response, stream_chat_response
from src.llm.profile_manager import ProfileConfig
from src.inference import config as endpoint_config
from src.inference import jev_client
from src.inference.remote_tts import RemoteTTS, StreamingSentenceChunker
from src.inference.remote_stt import transcribe_audio
from src.utility.response_cleaner import clean_response_for_tts
from src.utility.tracer import tracer
from src.utility.turn_end_decider import JevTurnEndDecider
from src.utility.interrupt_detector import InterruptDetector, WINDOW_SECONDS
import signal

def list_audio_devices() -> None:
    """List all available PulseAudio output sinks."""
    print("\nAvailable audio devices (PulseAudio sinks):")
    try:
        result = subprocess.run(['pactl', 'list', 'sinks'],
                              capture_output=True, text=True, check=True)
        print("\nFull audio device list:")
        for line in result.stdout.split('\n'):
            if any(key in line for key in ['Name:', 'Description:', 'State:']):
                print(line.strip())
            elif line.startswith('Sink #'):
                print(f"\n{line.strip()}")
    except subprocess.CalledProcessError as e:
        print(f"Error listing audio devices: {e}")
        sys.exit(1)

def launch_trace_panel() -> Optional[subprocess.Popen]:
    """Open the live trace panel in a new terminal window, if possible."""
    panel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src", "ui", "trace_panel.py")
    for terminal, flag in (("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e")):
        if shutil.which(terminal):
            try:
                proc = subprocess.Popen([terminal, flag, sys.executable, panel_path])
                print(f"Trace panel launched (terminal: {terminal})")
                return proc
            except OSError:
                continue
    print("No terminal emulator found for the trace panel; open another terminal and run:")
    print(f"  {sys.executable} {panel_path}")
    return None

async def validate_endpoints(model: Optional[str], tts_engine: RemoteTTS,
                             profile: Optional[ProfileConfig] = None) -> None:
    """Validate that the inference endpoints are reachable and the configured
    models are available on them.

    The active profile's TTS voice (when set) is validated eagerly here
    too, after the endpoint checks, so a bad voice fails startup with the
    available list instead of surfacing mid-conversation.

    Args:
        model: Chat model id selected by the user (None = from config).
        tts_engine: The initialized remote TTS engine.
        profile: The active persona profile (None = load it).

    Raises:
        ConnectionError: If an endpoint is unreachable.
        ValueError: If a configured model is not available on its endpoint.
    """
    chat_model = model or endpoint_config.chat_model()
    if not chat_model:
        raise ValueError(
            "No chat model configured. Set BELLA_CHAT_MODEL in .env to one of "
            "the model ids exposed by the endpoint."
        )

    chat_models = [m.get("id") for m in await endpoint_config.list_models("chat") if m.get("id")]
    if chat_model not in chat_models:
        raise ValueError(
            f"Chat model '{chat_model}' is not available on "
            f"{endpoint_config.base_url('chat')}. Available models: {chat_models}"
        )
    print(f"Chat endpoint OK ({len(chat_models)} models available, using '{chat_model}')")

    stt_model = endpoint_config.stt_model()
    if not stt_model:
        raise ValueError(
            "No STT model configured. Set BELLA_STT_MODEL in .env to one of "
            "the model ids exposed by the endpoint."
        )
    stt_models = [m.get("id") for m in await endpoint_config.list_models("stt") if m.get("id")]
    if stt_model not in stt_models:
        raise ValueError(
            f"STT model '{stt_model}' is not available on "
            f"{endpoint_config.base_url('stt')}. Available models: {stt_models}"
        )
    print(f"STT endpoint OK (using '{stt_model}')")

    await tts_engine.check()
    voices = await tts_engine.list_voices()
    print(f"TTS endpoint OK (using '{tts_engine.model}', "
          f"voice '{tts_engine.voice}'{', voices: ' + str(voices) if voices else ''})")

    # Profile TTS validation is eager (after the endpoint checks): the
    # voice list requires the endpoint, so it cannot run at profile load.
    # No-op when the profile leaves the TTS fields null.
    if profile is None:
        profile = ProfileConfig()
    await profile.validate_tts()
    overrides = {key: value for key, value in profile.tts().items() if value}
    if overrides:
        print(f"Profile TTS overrides OK: {overrides}")

async def init_tts_engine(sink_name: Optional[str] = None,
                          profile: Optional[ProfileConfig] = None) -> RemoteTTS:
    """Construct the remote TTS engine (no requests, no model loads — the
    plane is lazy, so the TTS model is warmed by warm_models()).

    The active profile's tts.model / tts.voice override the .env defaults
    when set; None keeps the .env default (voice is never bundled with a
    persona — it is an independently changeable profile field).

    Args:
        sink_name (str, optional): Name of PulseAudio sink to use
        profile (ProfileConfig, optional): The active persona profile
            (None = load it)

    Returns:
        RemoteTTS: Constructed TTS engine
    """
    print("\nInitializing remote TTS engine...")
    if profile is None:
        profile = ProfileConfig()
    tts = profile.tts()
    overrides = {key: tts[key] for key in ("model", "voice") if tts.get(key)}
    if overrides:
        print(f"Profile TTS overrides active: {overrides}")
    return RemoteTTS(sink_name=sink_name, **overrides)

def attach_turn_taking(recorder: BufferedRecorder) -> None:
    """Wire turn-taking (BELLA_EOU) onto the recorder per the flags.

    The recorder stays generic: with the flag OFF no decider is
    attached and its behavior is byte-for-byte today's fixed-timer
    loop. With the flag ON the Jev decider owns turn commits and the
    fixed timer becomes its fallback.
    """
    if endpoint_config.eou():
        recorder.turn_end_decider = JevTurnEndDecider()


def jev_warmup_needed() -> bool:
    """True when any turn-taking feature needs Jev warm at startup
    (either flag ON — both default ON, so normally always)."""
    return endpoint_config.eou() or endpoint_config.barge_in()


async def warm_models(model: Optional[str], tts_engine: RemoteTTS,
                      profile=None) -> None:
    """Trigger one harmless request per endpoint (TTS, chat, STT) so the
    configured models are loaded (warm) before the first utterance — and do
    it concurrently.

    The inference plane loads models lazily on first request. Firing all
    three warmups at once means the loads start immediately and queue
    back-to-back with no dead time, instead of each stage waiting for the
    previous one. The TTS request doubles as the audible audio-device
    check. Failures propagate: an unreachable model here would have failed
    the first turn anyway.

    Args:
        model: Chat model id selected by the user (None = from config).
        tts_engine: The constructed TTS engine (speech starts the TTS load).
    """
    print("\nWarming TTS, chat and STT models (one request each)...")
    tracer.event("state", state="WARMUP")

    # STT warmup: a short silent WAV is a valid, side-effect-free request.
    stt_model = endpoint_config.stt_model()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        warmup_wav = tmp.name
    warm_times = {}

    async def timed_warmup(name: str, model_id: str, coro) -> None:
        """Run one warmup request and record its own duration — not the
        gather total, so the trace shows what each endpoint really cost."""
        started = time.perf_counter()
        try:
            await coro
        finally:
            warm_times[name] = time.perf_counter() - started
            tracer.timed(f"warmup.{name}", started, model=model_id)

    try:
        with wave.open(warmup_wav, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\x00\x00" * 4800)  # 0.3 s of silence

        warmups = [
            timed_warmup("tts", tts_engine.model,
                         tts_engine.generate_speech("TTS system initialized.")),
            timed_warmup("chat", model or endpoint_config.chat_model(),
                         generate_chat_response(
                             user_input="Hi", history=[], model=model,
                             profile=profile, timeout=120.0
                         )),
            timed_warmup("stt", stt_model,
                         transcribe_audio(warmup_wav, model=stt_model)),
        ]
        if jev_warmup_needed():
            async def _jev_warmup() -> None:
                # One real decision: the goal is the model LOAD, not the
                # answer. The generous timeout (unlike the 0.5 s decide
                # default) lets a cold 2.4 s load complete here instead of
                # surfacing as a decision timeout mid-conversation. A
                # failure must not crash startup: with the flags ON the
                # app degrades to its fallbacks, so log and continue.
                try:
                    await jev_client.decide(
                        b"\x00\x00" * 4800,  # 0.3 s of int16 silence
                        "Is anyone speaking in this audio?",
                        timeout=30.0,
                    )
                except Exception as e:
                    print(f"\nJev warmup did not complete ({e}); "
                          "turn-taking decisions will use their fallbacks "
                          "until the endpoint answers.")
            warmups.append(timed_warmup("jev", jev_client.JEV_MODEL,
                                       _jev_warmup()))
        await asyncio.gather(*warmups)
    finally:
        os.unlink(warmup_wav)

    # Let the init message finish playing before the welcome message.
    await tts_engine.wait_until_done()

    jev_note = ""
    if "jev" in warm_times:
        jev_note = f", Jev warm in {warm_times.get('jev', 0):.1f}s"
    print(f"TTS model warm in {warm_times.get('tts', 0):.1f}s "
          f"(includes the one-time first-synthesis cost), "
          f"chat warm in {warm_times.get('chat', 0):.1f}s, "
          f"STT warm in {warm_times.get('stt', 0):.1f}s{jev_note}")

_EMPTY_RESPONSE_APOLOGY = (
    "I apologize, but I'm having trouble generating a response. "
    "Please make sure the inference endpoint is running."
)


async def _race_interrupt(work, interrupt_fired):
    """Await `work` (task or coroutine) but return early on an interrupt.

    The loop's deterministic interrupt seam: instead of the detector's
    callback racing the loop's awaits (a cancelled task raises
    CancelledError, which `except Exception` does NOT catch and which
    would kill the loop), the loop races the turn work against the
    interrupt event and settles everything sequentially.

    Returns:
        (result, interrupted, work_task). When interrupted, result is
        None and work_task is STILL RUNNING — the caller settles it
        (cancel_turn_task for a streaming turn; await after tts.stop()
        for a playback wait). When work completed first, interrupted
        is False and result is its result (or raises its exception).
        An interrupt that fires concurrently with normal completion
        wins: the user spoke during the turn's final moments.
    """
    work_task = asyncio.ensure_future(work)
    if interrupt_fired is None:
        return await work_task, False, work_task
    interrupt_wait = asyncio.ensure_future(interrupt_fired.wait())
    done, _ = await asyncio.wait({work_task, interrupt_wait},
                                 return_when=asyncio.FIRST_COMPLETED)
    if interrupt_wait in done and interrupt_fired.is_set():
        return None, True, work_task
    interrupt_wait.cancel()
    try:
        await interrupt_wait
    except (asyncio.CancelledError, Exception):
        pass
    return work_task.result(), False, work_task


async def _cleanup_monitor_turn(recorder, detector_task, turn_active):
    """Settle monitor state after a barge-in turn ended any way
    (normal end, interrupt, degradation, error): stop the detector,
    exit monitor mode, discard any monitored speech — reactions are
    v1-silent (spec future-consideration). Idempotent."""
    turn_active["on"] = False
    if detector_task is not None and not detector_task.done():
        detector_task.cancel()
        try:
            await detector_task
        except (asyncio.CancelledError, Exception):
            pass
    # Discard leftover monitored speech (reactions are v1-silent,
    # spec future-consideration) — but never touch a recorder that
    # already left monitor mode: an interrupt PROMOTED its speech to
    # the live turn, and the degrade path harvested on its own.
    # The discarded clip is STT'd for the TRACE only: live stop-testing
    # showed reaction-vs-attempt classification is otherwise impossible
    # to reconstruct (the audio is gone by evaluation time). Nothing
    # enters the transcript — v1-silence is unchanged.
    if recorder.monitor_mode:
        path = recorder.harvest_interrupt_clip()
        if path:
            try:
                text = await transcribe_audio(path)
                if text:
                    tracer.event("interrupt.discard", text=text)
            except Exception:
                pass  # tracing must never break the cleanup
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass


async def cancel_turn_task(task: asyncio.Task, ceiling: float = 0.5) -> bool:
    """Cancel a live turn task and await it within a time ceiling.

    stop() is a request, not a barrier: a caller that needs synchronous
    cancellation awaits the turn task here. The ceiling is budgeted, not
    guessed (measured worst cases: Jev decision 60 ms under TTS load,
    TTS stop is a queue drain) — exceeding it means the task is
    genuinely stuck: log it, report False, and let the turn-epoch
    discipline discard its late chunks.

    Args:
        task: The streaming turn task.
        ceiling: Maximum seconds to wait for the cancellation to land.

    Returns:
        True when the task ended (or was already done), False if it
        refused to cancel within the ceiling.
    """
    if task.done():
        return True
    task.cancel()
    try:
        await asyncio.wait_for(task, ceiling)
    except asyncio.CancelledError:
        return True
    except TimeoutError:
        logging.warning(
            f"Turn task {task.get_name()} did not cancel within {ceiling}s; "
            "leaving it to the epoch discard"
        )
        return False


async def speak_streaming_response(
    tts_engine: RemoteTTS,
    deltas: AsyncIterator[str],
    *,
    turn_started: float,
    history: List[str],
    user_input: str,
    is_active: Callable[[], bool],
) -> Tuple[str, bool]:
    """Consume a chat token stream, speaking completed sentences as they arrive.

    Joins the streaming chat layer and the incremental chunker: each delta
    feeds the chunker; every completed chunk is cleaned and handed to TTS
    immediately, so first audio plays after roughly the first sentence
    instead of after the full response.

    Cancellation seams (interrupt = discard, never flush):
    - `is_active` (loop-owned turn epoch) and `tts_engine.is_stopped` are
      checked BEFORE handing over each chunk — generate_speech resets
      is_stopped at its start, so the flag is only trustworthy before a
      handover.
    - On cancellation (CancelledError) the chunker's pending text is
      dropped, never spoken; history still records what was accumulated.
    - History (user input + the assistant entry as heard — markdown
      artifacts stripped) is appended exactly once, in `finally` —
      normal end, error, and cancellation all record the turn.

    Args:
        tts_engine: TTS engine (sequential per-chunk synthesis is the
            implicit backpressure — the stream cannot run far ahead).
        deltas: Async iterator of clean text deltas (stream_chat_response).
        turn_started: perf_counter zero-point at turn commit — the origin
            of the chat.first_token trace event.
        history: Conversation history list; receives one user + one
            assistant entry (heard text, markdown stripped) on exit.
        user_input: What the user said this turn.
        is_active: Closure over the loop-level turn epoch; False means a
            newer turn owns the loop and late chunks must be discarded.

    Returns:
        (accumulated raw response text, completed flag)
    """
    # A new turn starts fresh: a previous turn's interrupt leaves
    # is_stopped set on the engine (stop() is the drain; generate_speech
    # resets the flag only at ITS start, which the pre-handover check
    # never reaches) — a stale flag silently declines every chunk of
    # this turn. The epoch discipline already killed the old turn; a
    # stop DURING this turn re-sets the flag and the per-chunk checks
    # still see it (live session 3: every post-interrupt turn was
    # muted until this reset).
    tts_engine.is_stopped = False

    chunker = StreamingSentenceChunker()
    accumulated = ""
    # PH4TSK4 (heard-only transcript): the chunks actually handed to TTS.
    # On an interrupted turn the assistant entry is what the user HEARD
    # (binding principle 2) — the unspoken remainder goes to the tracer,
    # never to the model's context.
    spoken_chunks = []
    completed = False
    speaking_state_emitted = False
    chunk_index = 0

    async def speak_chunk(chunk: str) -> bool:
        """Hand one chunk to TTS; False when the turn must stop consuming."""
        nonlocal speaking_state_emitted, chunk_index
        if tts_engine.is_stopped or not is_active():
            return False
        cleaned = clean_response_for_tts(chunk)
        if not cleaned:
            return True  # nothing speakable; keep consuming
        if not speaking_state_emitted:
            # Lazy: a turn cancelled before first audio never marks SPEAKING.
            tracer.event("state", state="SPEAKING")
            speaking_state_emitted = True
        await tts_engine.generate_speech(cleaned, stream=True)
        spoken_chunks.append(cleaned)
        tracer.event("chat.chunk", index=chunk_index, text=chunk[:80])
        chunk_index += 1
        return True

    try:
        first_token_seen = False
        try:
            async for delta in deltas:
                if not first_token_seen:
                    first_token_seen = True
                    tracer.timed("chat.first_token", turn_started)
                accumulated += delta
                for chunk in chunker.feed(delta):
                    if not await speak_chunk(chunk):
                        return accumulated, False
        except Exception as e:
            # Mid-stream failure: speak what already arrived, mark the turn
            # incomplete — no worse than today's error path.
            logging.error(f"Streaming turn failed mid-stream: {e}")
            completed = False
        else:
            for chunk in chunker.flush():
                if not await speak_chunk(chunk):
                    return accumulated, False
            completed = True
    finally:
        # Interrupted turns record what was HEARD at chunk granularity —
        # no tags, cut mid-flow; the full raw response is traced as the
        # remainder, never appended to the model's context. An interrupt
        # before first audio yields an EMPTY entry (history alternation
        # is index-parity based and must not shift).
        interrupted = not is_active()
        # History mirrors what was HEARD: interrupted turns record the
        # spoken chunks, normal turns record the accumulated text with
        # markdown artifacts (asterisk emphasis, code ticks) stripped —
        # the model never reads its own formatting habits back as
        # examples. An interrupt before first audio yields an EMPTY
        # entry (history alternation is index-parity based and must
        # not shift).
        assistant_entry = (" ".join(spoken_chunks) if interrupted
                          else clean_response_for_tts(accumulated))
        history.append(user_input)
        history.append(assistant_entry)
        if interrupted:
            tracer.event("turn.remainder", text=accumulated)
        tracer.event("stream.complete", complete=completed)
    return accumulated, completed


def sync_live_settings(tts_engine) -> None:
    """Apply live voice/model picks to the running session."""
    settings = settings_store.load_settings()
    voice = settings.get("voice")
    if voice and voice != tts_engine.voice:
        tts_engine.voice = voice
    model = settings.get("chat_model")
    if model and os.environ.get("BELLA_CHAT_MODEL") != model:
        os.environ["BELLA_CHAT_MODEL"] = model


async def main_interaction_loop(model: str = None, sink_name: Optional[str] = None, visualizer_proc: Optional[subprocess.Popen] = None) -> None:
    """Main loop for capturing speech, generating responses, and playing audio.

    Args:
        model (str, optional): Chat model id. If None, uses BELLA_CHAT_MODEL from .env
        sink_name (str, optional): Name of PulseAudio sink to use for output
        visualizer_proc (subprocess.Popen, optional): Handle to the visualizer process
    """
    async def monitor_visualizer(proc):
        if proc is None:
            return
        while True:
            if proc.poll() is not None:
                print("\nVisualizer window closed. Shutting down...")
                # Trigger a SIGINT to the main process to initiate shutdown
                os.kill(os.getpid(), signal.SIGINT)
                break
            await asyncio.sleep(0.5)

    print("\nInitializing voice assistant components...")
    tracer.reset()
    tts_engine = None
    recorder = None
    vis_monitor_task = None
    turn_task = None

    try:
        # The active persona profile, constructed once, eagerly: it owns the
        # prompt selections (via the composer's PromptConfig) and the TTS
        # overrides, and a broken profile must fail startup HERE, not on
        # the first utterance.
        profile = ProfileConfig()

        # Construct the TTS client (fast; no requests yet)
        tts_engine = await init_tts_engine(sink_name, profile)

        # Start visualizer monitor
        if visualizer_proc:
            vis_monitor_task = asyncio.create_task(monitor_visualizer(visualizer_proc))

        # Validate all endpoints and configured models (inventory only —
        # no model loads happen here; includes the profile's TTS voice)
        await validate_endpoints(model, tts_engine, profile)

        print(f"\nUsing chat model: {model or endpoint_config.chat_model()}")

        # Preload TTS, chat and STT concurrently so the loads start
        # immediately and queue back-to-back; the welcome message plays
        # only once everything is warm.
        await warm_models(model, tts_engine, profile)

        welcome_message = "Voice Assistant ready! Start speaking when ready."

        await tts_engine.generate_speech(welcome_message)
        # Wait for the welcome message to finish playing before starting the recorder
        await tts_engine.wait_until_done()

        print("\nSay 'stop' or 'exit' to end the conversation.\n")

        # Create audio session manager with debug mode
        audio_manager = AudioSessionManager(gap_timeout=2.0, debug=True)
        recorder = BufferedRecorder()
        attach_turn_taking(recorder)

        # Connect recorder to audio manager
        audio_manager.set_recorder(recorder)

        # Initialize audio settings
        recorder.initialize_audio_settings()

        # Conversation history
        conversation_history = []
        # Turn-taking seams: loop-owned epoch (stale-turn discard) and the
        # live streaming turn task (cancelled on shutdown; the interrupt
        # caller arrives with turn-taking stage 1).
        turn_epoch = 0
        # Barge-in state, settled at the top of each iteration (one
        # idempotent place for every turn end: normal, interrupt,
        # degradation, error).
        promoted_turn = False
        turn_active = None
        detector_task = None

        while True:
            try:
                # Barge-in hygiene: a turn that ended in ANY way leaves
                # monitor state for this point to settle before listening
                # resumes.
                if turn_active is not None:
                    await _cleanup_monitor_turn(recorder, detector_task,
                                                turn_active)
                    turn_active = None

                if promoted_turn:
                    # The interrupting utterance is LIVE in the recorder
                    # (monitor speech promoted to a recording turn at
                    # trigger time — harvest-at-trigger split real
                    # utterances mid-sentence, live session 4). The EOU
                    # path commits it like any turn; resume_session()
                    # would stop+reset and wipe it, so the session simply
                    # polls the recorder that is already recording.
                    promoted_turn = False
                    tracer.event("state", state="LISTENING")
                    turn_started = time.perf_counter()
                    transcribed_text, segments = await audio_manager.start_session()
                else:
                    # Reset states for new interaction through the manager
                    print("\nWaiting for voice...")
                    tracer.event("state", state="LISTENING")
                    turn_started = time.perf_counter()
                    await audio_manager.resume_session()

                    # Wait for complete utterance
                    transcribed_text, segments = await audio_manager.start_session()

                if not transcribed_text:
                    print("\nNo speech detected, continuing...")
                    continue

                print(f"\nYou said: {transcribed_text}")
                tracer.event("turn.heard", text=transcribed_text)

                if any(word in transcribed_text.lower() for word in ['exit']):
                    await tts_engine.generate_speech("Goodbye!")
                    await tts_engine.wait_until_done()
                    break

                sync_live_settings(tts_engine)

                # Turn start. One epoch per turn regardless of flags —
                # the streaming consumer's stale-turn guard and the
                # interrupt detector's trace both key on it.
                turn_epoch += 1
                epoch = turn_epoch
                interrupt_fired = None
                if endpoint_config.barge_in():
                    # Barge-in: the recorder stays live in monitor mode;
                    # the interrupt detector owns interpretation from
                    # here through playback (pre-first-audio included).
                    interrupt_fired = asyncio.Event()
                    turn_active = {"on": True}
                    recorder.enter_monitor_mode()
                    if not recorder.is_recording:
                        await recorder.start_recording()

                    async def _degrade():
                        # The detector already traced interrupt.degrade;
                        # exit monitor + hard-stop the recorder exactly
                        # like the flag-off path. Playback is untouched:
                        # barge-in is off for the rest of this turn.
                        path = recorder.harvest_interrupt_clip()
                        if path:
                            os.unlink(path)
                        recorder.should_stop = True
                        recorder.is_recording = False
                        await recorder.stop_recording()

                    detector_task = asyncio.create_task(
                        InterruptDetector().run(
                            window_source=lambda: recorder.snapshot(WINDOW_SECONDS),
                            on_interrupt=interrupt_fired.set,
                            is_active=lambda: (turn_active["on"]
                                               and not interrupt_fired.is_set()),
                            on_degraded=_degrade,
                            epoch=epoch,
                        )
                    )
                else:
                    # Fully stop recording while processing response
                    print("\nRecording paused...")
                    recorder.should_stop = True
                    recorder.is_recording = False
                    await audio_manager.pause_session()
                    await asyncio.sleep(0.3)  # Give more time to ensure stop

                # Generate response via the chat endpoint
                print(f"\nThinking... (using {model or endpoint_config.chat_model()})")
                tracer.event("state", state="THINKING")
                chat_started = time.perf_counter()

                if endpoint_config.stream_chat():
                    # Streaming turn: sentences speak while generation runs.
                    # The turn epoch was bumped at turn start; the consumer
                    # discards late chunks of a stale turn (the interrupt
                    # bumps the epoch before cancelling).
                    turn_committed = time.perf_counter()
                    deltas = stream_chat_response(
                        user_input=transcribed_text,
                        history=conversation_history[-10:],
                        model=model,
                        profile=profile,
                        timeout=120.0
                    )
                    turn_task = asyncio.create_task(speak_streaming_response(
                        tts_engine, deltas,
                        turn_started=turn_committed,
                        history=conversation_history,
                        user_input=transcribed_text,
                        is_active=lambda: turn_epoch == epoch,
                    ))
                    speaking_started = time.perf_counter()
                    try:
                        result, interrupted, work = await _race_interrupt(
                            turn_task, interrupt_fired)
                        if interrupted:
                            # The documented recipe, settled sequentially:
                            # bump the epoch (late chunks discard), drain
                            # TTS (no tail audio), cancel within the
                            # ceiling; the monitored speech becomes the
                            # LIVE next turn (the EOU path commits it
                            # when the user actually finishes speaking).
                            turn_epoch += 1
                            tts_engine.stop()
                            await cancel_turn_task(work)
                            promoted_turn = recorder.promote_monitor_to_recording()
                            print("\nInterrupted.")
                            continue
                        response, stream_completed = result
                    except Exception as e:
                        print(f"\nError during streaming turn: {e}")
                        continue
                    finally:
                        turn_task = None

                    spoken_text = clean_response_for_tts(response)
                    print(f"\nAssistant: {spoken_text}")
                    if not spoken_text:
                        # Same empty-response behavior as the non-streaming path
                        await tts_engine.generate_speech(_EMPTY_RESPONSE_APOLOGY)
                    if not stream_completed:
                        print("\nNote: response was incomplete; what arrived was spoken.")

                    # Playback tail: race the queue drain against a late
                    # interrupt (the detector is alive through the final
                    # audio). No consumer remains to invalidate — the
                    # epoch stays; tts.stop() drains the unspoken chunks.
                    result, interrupted, work = await _race_interrupt(
                        tts_engine.wait_until_done(), interrupt_fired)
                    if interrupted:
                        tts_engine.stop()
                        await work  # the drain ends the wait promptly
                        promoted_turn = recorder.promote_monitor_to_recording()
                        print("\nInterrupted.")
                        continue
                    tracer.timed("speaking", speaking_started,
                                 total_ms=round((time.perf_counter() - turn_started) * 1000))
                    print("\n" + "="*50)
                    continue

                # Simple generation
                response = await generate_chat_response(
                    user_input=transcribed_text,
                    history=conversation_history[-10:], # Recent turns as role-labeled messages
                    model=model,
                    profile=profile,
                    timeout=120.0
                )
                tracer.timed("chat", chat_started, model=model or endpoint_config.chat_model(),
                             text=response[:80])
                speaking_started = time.perf_counter()

                cleaned_response = clean_response_for_tts(response)
                print(f"Assistant: {cleaned_response}")

                # Update conversation history — the model sees what was
                # heard, markdown artifacts and all stripped, so it never
                # reads its own asterisk habits back as an example
                conversation_history.append(transcribed_text)  # User input
                conversation_history.append(cleaned_response)  # Assistant response

                # Convert response to speech and play it
                print("\nGenerating speech...")
                tracer.event("state", state="SPEAKING")
                try:
                    # stream=True splits into sentence chunks for lower latency
                    await tts_engine.generate_speech(cleaned_response, stream=True)
                    # STREAM_CHAT OFF + BARGE_IN ON: generation is already
                    # complete, so the interrupt is tts.stop() alone (the
                    # matrix cell) — raced against the playback wait.
                    result, interrupted, work = await _race_interrupt(
                        tts_engine.wait_until_done(), interrupt_fired)
                    if interrupted:
                        tts_engine.stop()
                        await work
                        promoted_turn = recorder.promote_monitor_to_recording()
                        print("\nInterrupted.")
                        continue
                    # Wait for all segments to finish playing before resuming recording
                    # This prevents the microphone from picking up the assistant's own voice
                    tracer.timed("speaking", speaking_started,
                                 total_ms=round((time.perf_counter() - turn_started) * 1000))
                except Exception as e:
                    print(f"\nError during speech generation: {e}")
                    continue

                print("\n" + "="*50)

            except Exception as e:
                print(f"\nError in interaction loop: {e}")
                break # Break the while loop on error

    except Exception as e:
        print(f"\nFatal error in main loop: {e}")

    finally:
        # Ensure everything is properly cleaned up
        print("\nCleaning up...")

        if turn_task:
            await cancel_turn_task(turn_task)

        if detector_task:
            detector_task.cancel()

        if vis_monitor_task:
            vis_monitor_task.cancel()

        if recorder:
            try:
                # Ensure we stop recording before loop closes to avoid pipe errors
                await recorder.stop_recording()
            except Exception as e:
                print(f"Error stopping recorder: {e}")
        if tts_engine:
            try:
                # Call async shutdown to clean up background worker and subprocesses
                await tts_engine.shutdown()
            except Exception as e:
                print(f"Error during TTS shutdown: {e}")
        print("\nGoodbye!")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Voice Assistant with remote LLM, TTS and STT endpoints")
    parser.add_argument(
        "--model",
        default=None,
        help="Chat model id to use. If not specified, uses BELLA_CHAT_MODEL from .env"
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List available audio devices and exit"
    )
    parser.add_argument(
        "--sink",
        type=str,
        help="Name of PulseAudio sink to use"
    )
    parser.add_argument(
        "--no-visualizer",
        action="store_true",
        help="Do not launch the Bella Voice Visualizer"
    )
    parser.add_argument(
        "--panel",
        action="store_true",
        help="Open a live trace panel in a new terminal (stage timings and events)"
    )

    args = parser.parse_args()

    # Handle informational flags before any process is spawned
    if args.list_devices:
        list_audio_devices()
        sys.exit(0)

    settings_store.apply_to_env()

    panel_proc = None
    if args.panel:
        panel_proc = launch_trace_panel()

    # Launch the visualizer as a separate process unless disabled
    visualizer_proc = None
    if not args.no_visualizer:
        print("Launching visualizer...")
        visualizer_path = os.path.join(os.path.dirname(__file__), "src", "ui", "bella_visualizer.py")

        # Prepare environment with sink information if provided
        env = os.environ.copy()
        if args.sink:
            env["BELLA_SINK"] = args.sink

        # Redirect output to a log file for debugging
        vis_log = open("visualizer.log", "w")
        visualizer_proc = subprocess.Popen(
            [sys.executable, visualizer_path],
            stdout=vis_log,
            stderr=subprocess.STDOUT,
            env=env
        )
        print(f"Visualizer launched with PID {visualizer_proc.pid}")

    # Register signal handlers for robust cleanup
    def handle_exit_signal(sig, frame):
        # Raising KeyboardInterrupt is the most reliable way to trigger
        # the 'finally' blocks and cleanup logic in an asyncio.run context.
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, handle_exit_signal)
    signal.signal(signal.SIGTERM, handle_exit_signal)

    try:
        asyncio.run(main_interaction_loop(args.model, args.sink, visualizer_proc))
    except KeyboardInterrupt:
        print("\nShutting down Bella gracefully...")
    except Exception as e:
        print(f"\nFatal error: {e}")
        sys.exit(1)
    finally:
        # Ensure the visualizer process is terminated when the app exits
        if visualizer_proc is not None:
            try:
                print("Stopping visualizer...")
                visualizer_proc.terminate()
                try:
                    visualizer_proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    visualizer_proc.kill()
            except Exception:
                pass

        # Final safety pkill for the audio I/O subprocesses this app spawned
        try:
            subprocess.run(['pkill', '-f', 'parec'], capture_output=True, check=False)
            subprocess.run(['pkill', '-f', 'paplay'], capture_output=True, check=False)
        except Exception:
            pass

        print("Goodbye!")
