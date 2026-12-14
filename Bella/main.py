"""Main application module for the voice assistant.

Bella is a realtime voice-chat client: it records speech, transcribes it via a
remote STT endpoint, generates responses via a remote chat endpoint and speaks
them via a remote TTS endpoint. All inference runs on external
OpenAI-compatible servers (configured in .env) — this process owns no models,
GPUs or model lifecycles.
"""
import subprocess
import asyncio
import argparse
import json
import tempfile
import logging
from typing import Dict, Any, Optional
import os
import sys

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Add project root directory to Python path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "src")))

from src.utility.audio_session_manager import AudioSessionManager
from src.utility.buffered_recorder import BufferedRecorder
from src.llm.chat_manager import generate_chat_response
from src.inference import config as endpoint_config
from src.inference.remote_tts import RemoteTTS
from src.utility.response_cleaner import clean_response_for_tts
import signal

# Path to the search signal file used by web_search_mcp
SEARCH_SIGNAL_PATH = os.path.join(tempfile.gettempdir(), "bella_search_status.json")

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

async def check_search_signal() -> Optional[Dict[str, Any]]:
    """Check if a search operation is in progress by reading the signal file.

    Returns:
        Optional[Dict[str, Any]]: Search signal data if a search is in progress
    """
    if os.path.exists(SEARCH_SIGNAL_PATH):
        try:
            with open(SEARCH_SIGNAL_PATH, "r") as f:
                signal_data = json.load(f)

            # Only return if status is "searching" (active search)
            if signal_data.get("status") == "searching":
                return signal_data
        except Exception:
            pass
    return None

async def wait_for_search_completion(timeout: float = 30.0) -> Optional[Dict[str, Any]]:
    """Wait for a search operation to complete.

    Args:
        timeout: Maximum time to wait for completion in seconds

    Returns:
        Optional[Dict[str, Any]]: Final search status or None if timed out
    """
    start_time = asyncio.get_event_loop().time()

    while (asyncio.get_event_loop().time() - start_time) < timeout:
        if os.path.exists(SEARCH_SIGNAL_PATH):
            try:
                with open(SEARCH_SIGNAL_PATH, "r") as f:
                    signal_data = json.load(f)

                # If status is "completed" or "failed", search is done
                if signal_data.get("status") in ["completed", "failed"]:
                    return signal_data
            except Exception:
                pass

        await asyncio.sleep(0.5)  # Check twice per second

    return None  # Timed out

async def validate_endpoints(model: Optional[str], tts_engine: RemoteTTS) -> None:
    """Validate that the inference endpoints are reachable and the configured
    models are available on them.

    Args:
        model: Chat model id selected by the user (None = from config).
        tts_engine: The initialized remote TTS engine.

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

async def init_tts_engine(sink_name: Optional[str] = None) -> RemoteTTS:
    """Initialize the remote TTS engine.

    Args:
        sink_name (str, optional): Name of PulseAudio sink to use

    Returns:
        RemoteTTS: Initialized TTS engine
    """
    print("\nInitializing remote TTS engine...")
    engine = RemoteTTS(sink_name=sink_name)
    await engine.generate_speech("TTS system initialized.")
    await engine.wait_until_done()
    return engine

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
    tts_engine = None
    recorder = None
    vis_monitor_task = None

    try:
        # Initialize TTS
        tts_engine = await init_tts_engine(sink_name)

        # Start visualizer monitor
        if visualizer_proc:
            vis_monitor_task = asyncio.create_task(monitor_visualizer(visualizer_proc))

        # Validate all endpoints and configured models before the first utterance
        await validate_endpoints(model, tts_engine)

        print(f"\nUsing chat model: {model or endpoint_config.chat_model()}")

        welcome_message = "Voice Assistant ready! Start speaking when ready."

        await tts_engine.generate_speech(welcome_message)
        # Wait for the welcome message to finish playing before starting the recorder
        await tts_engine.wait_until_done()

        print("\nSay 'stop' or 'exit' to end the conversation.\n")

        # Create audio session manager with debug mode
        audio_manager = AudioSessionManager(gap_timeout=2.0, debug=True)
        recorder = BufferedRecorder()

        # Connect recorder to audio manager
        audio_manager.set_recorder(recorder)

        # Initialize audio settings
        recorder.initialize_audio_settings()

        # Conversation history
        conversation_history = []

        while True:
            try:
                # Reset states for new interaction through the manager
                print("\nWaiting for voice...")
                await audio_manager.resume_session()

                # Wait for complete utterance
                transcribed_text, segments = await audio_manager.start_session()

                if not transcribed_text:
                    print("\nNo speech detected, continuing...")
                    continue

                print(f"\nYou said: {transcribed_text}")

                if any(word in transcribed_text.lower() for word in ['exit']):
                    await tts_engine.generate_speech("Goodbye!")
                    await tts_engine.wait_until_done()
                    break

                # Fully stop recording while processing response
                print("\nRecording paused...")
                recorder.should_stop = True
                recorder.is_recording = False
                await audio_manager.pause_session()
                await asyncio.sleep(0.3)  # Give more time to ensure stop

                # Format conversation history for context
                formatted_history = []
                for i, entry in enumerate(conversation_history):
                    role = "user" if i % 2 == 0 else "assistant"
                    formatted_history.append({"role": role, "content": entry})

                # Generate response via the chat endpoint
                print(f"\nThinking... (using {model or endpoint_config.chat_model()})")

                # Simple generation
                response = await generate_chat_response(
                    user_input=transcribed_text,
                    history_context="\n".join(conversation_history[-10:]), # Pass recent history string
                    model=model,
                    timeout=120.0
                )

                print(f"Assistant: {response}")

                # Update conversation history
                conversation_history.append(transcribed_text)  # User input
                conversation_history.append(response)  # Assistant response

                # Convert response to speech and play it
                print("\nGenerating speech...")
                try:
                    cleaned_response = clean_response_for_tts(response)
                    # stream=True splits into sentence chunks for lower latency
                    await tts_engine.generate_speech(cleaned_response, stream=True)
                    # Wait for all segments to finish playing before resuming recording
                    # This prevents the microphone from picking up the assistant's own voice
                    await tts_engine.wait_until_done()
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

    args = parser.parse_args()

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
        if args.list_devices:
            list_audio_devices()
            sys.exit(0)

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
