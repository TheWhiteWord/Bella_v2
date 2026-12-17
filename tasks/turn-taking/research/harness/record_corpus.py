#!/usr/bin/env python3
"""Guided corpus recorder for the Spike C evaluation (turn-taking).

Records the evaluation corpus from the REAL headset mic, class by
class, with labeled WAVs and a manifest — the corpus Jev's endpointing
and barge-in accuracy is measured on. Read SESSION-GUIDE.md first.

Usage (from the repo root):
    uv run python tasks/turn-taking/research/harness/record_corpus.py
    ... --check                      validate the environment
    ... --class turn --seconds 5 --count 2 [--out-dir /tmp/x]
                                       scripted fixed-duration takes
    ... --generate-story | --playback-file <wav> | --sink <sink>

Standalone by design: no app imports, stdlib + dotenv + httpx only.
"""
import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HARNESS_DIR.parents[3]
# the corpus lives with the decision_model evaluation suite now
CORPUS_DIR = REPO_ROOT / "evaluation" / "llm" / "decision_model_corpus"
STORY_PATH = HARNESS_DIR / "story.txt"
LABELS_PATH = CORPUS_DIR / "labels.json"
MANIFEST_PATH = CORPUS_DIR / "MANIFEST.md"

RATE = 16000
SAMPLE_WIDTH = 2  # int16 mono
POST_ROLL_S = 3.0
MIN_TAKE_S = 0.5

# The app recorder's exact capture command (buffered_recorder.py).
PAREC_CMD = [
    "parec", "--format=s16le", "--rate", "16000", "--channels", "1",
    "--latency-msec=30", "--process-time-msec=30",
]

CLASSES = {
    "turn": {
        "label": "Complete conversational turn",
        "instructions": (
            "Say ONE complete utterance, the way you would talk to Bella:\n"
            "    a question, a request, an answer — your natural pace.\n"
            "    Finish it, then stay quiet; a 3 s silence tail is kept."
        ),
        "playback": False,
    },
    "pause": {
        "label": "Turn with a thinking pause",
        "instructions": (
            "Start a sentence, PAUSE 2-4 s mid-sentence as if thinking\n"
            "    (do not end the sentence!), then finish the utterance.\n"
            "    The pause must feel like real hesitation, not a count."
        ),
        "playback": False,
    },
    "playback-silent": {
        "label": "Mic during playback — nobody speaks",
        "instructions": (
            "Bella's story plays in your headset. Just listen — do not\n"
            "    speak, do not mutter. Stay quiet until it stops."
        ),
        "playback": True,
    },
    "playback-interrupt": {
        "label": "Mic during playback — real interrupt",
        "instructions": (
            "Bella's story plays. Part-way through, interrupt her the way\n"
            "    you really would: 'wait, stop, go back a second—'. Speak\n"
            "    a full short utterance, then stay quiet (tail is kept)."
        ),
        "playback": True,
    },
    "reaction": {
        "label": "Mic during playback — natural reaction",
        "instructions": (
            "Bella's story plays. React to it WITHOUT wanting to stop her:\n"
            "    'aah funny', a laugh, 'mm-hm', an aside to yourself.\n"
            "    React 2-3 times through the story, then let it play out."
        ),
        "playback": True,
    },
}


def load_env() -> None:
    """Load Bella's .env without overriding the live environment."""
    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / "Bella" / ".env", override=False)
    except ImportError:
        pass


def tts_base_url() -> str:
    import os
    url = os.getenv("BELLA_TTS_BASE_URL") or os.getenv("BELLA_BASE_URL") or "http://localhost:8080/v1"
    return url.strip().rstrip("/")


def playback_wav_path(out_dir: Path) -> Path:
    return out_dir / "playback_story.wav"


class MicRecorder:
    """Raw PCM capture from parec, drained on a thread so the pipe
    never fills while the main thread waits for input()."""

    def __init__(self):
        self._proc = None
        self._chunks = []
        self._thread = None

    def start(self) -> None:
        self._chunks = []
        self._proc = subprocess.Popen(
            PAREC_CMD, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )

        def drain():
            while True:
                data = self._proc.stdout.read(9600)  # ~300 ms of audio
                if not data:
                    return
                self._chunks.append(data)

        self._thread = threading.Thread(target=drain, daemon=True)
        self._thread.start()

    def stop_after(self, post_roll_s: float) -> bytes:
        """Keep capturing the silence tail, then stop and return PCM."""
        print(f"    keeping a {post_roll_s:.0f} s real silence tail...")
        for remaining in range(int(post_roll_s), 0, -1):
            print(f"      {remaining}...")
            time.sleep(1.0)
        self._proc.terminate()
        try:
            self._proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
        self._thread.join(timeout=2.0)
        return b"".join(self._chunks)

    def stop_now(self) -> bytes:
        self._proc.terminate()
        try:
            self._proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
        self._thread.join(timeout=2.0)
        return b"".join(self._chunks)


def save_wav(path: Path, pcm: bytes) -> float:
    """Write PCM as a 16 kHz mono WAV; returns duration in seconds."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(RATE)
        wf.writeframes(pcm)
    return len(pcm) / (RATE * SAMPLE_WIDTH)


def load_labels(out_dir: Path) -> list:
    labels_path = out_dir / "labels.json"
    if labels_path.exists():
        return json.loads(labels_path.read_text())
    return []


def append_label(out_dir: Path, filename: str, cls: str, note: str) -> None:
    labels_path = out_dir / "labels.json"
    labels = load_labels(out_dir)
    labels.append({
        "file": filename,
        "class": cls,
        "note": note,
        "recorded": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    labels_path.write_text(json.dumps(labels, indent=2) + "\n")

    manifest = out_dir / "MANIFEST.md"
    if not manifest.exists():
        manifest.write_text(
            "# Spike C corpus manifest\n\n"
            "Human-readable record of every corpus take. Audio files are\n"
            "gitignored; this manifest and labels.json are committed.\n"
            "Classes: turn | pause | playback-silent | playback-interrupt |\n"
            "reaction.\n\n"
            "| file | class | note | recorded (UTC) |\n"
            "|---|---|---|---|\n"
        )
    with manifest.open("a") as fh:
        note = note.replace("|", "/")
        fh.write(f"| {filename} | {cls} | {note or '—'} | "
                 f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} |\n")


def next_filename(out_dir: Path, cls: str) -> str:
    count = sum(1 for entry in load_labels(out_dir) if entry["class"] == cls)
    return f"{cls}_{count + 1:03d}.wav"


def start_playback(out_dir: Path, sink):
    path = playback_wav_path(out_dir)
    cmd = ["paplay", str(path)]
    if sink:
        cmd.append(f"--sink-name={sink}")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def record_take(cls: str, out_dir: Path, sink, note: str) -> None:
    spec = CLASSES[cls]
    print(f"\n=== {spec['label']} ===")
    print(spec["instructions"])
    input("\n  Press Enter to START (recording begins immediately)...")
    recorder = MicRecorder()
    recorder.start()
    player = start_playback(out_dir, sink) if spec["playback"] else None
    if player:
        print("    (story playing in the headset)")
    try:
        input("\n  Press Enter when the take is done...")
    except KeyboardInterrupt:
        print("\n  Take aborted.")
        recorder.stop_now()
        if player:
            player.terminate()
        return
    pcm = recorder.stop_after(POST_ROLL_S)
    if player:
        player.terminate()
    if len(pcm) < MIN_TAKE_S * RATE * SAMPLE_WIDTH:
        print("  Too short — take discarded.")
        return
    filename = next_filename(out_dir, cls)
    duration = save_wav(out_dir / filename, pcm)
    append_label(out_dir, filename, cls, note)
    print(f"  Saved {filename} ({duration:.1f} s)")


def record_scripted(cls: str, out_dir: Path, seconds: float, count: int) -> None:
    """Fixed-duration takes without prompts (smoke / scripted use)."""
    for i in range(count):
        name = f"{cls}_scripted_{i + 1:03d}.wav"
        print(f"Recording {name}: {seconds:.0f} s...")
        recorder = MicRecorder()
        recorder.start()
        time.sleep(seconds)
        pcm = recorder.stop_now()
        duration = save_wav(out_dir / name, pcm)
        print(f"  Saved {name} ({duration:.1f} s)")
        if i + 1 < count:
            time.sleep(1.0)


def generate_story(out_dir: Path) -> None:
    import httpx
    import os

    story = STORY_PATH.read_text()
    model = os.getenv("BELLA_TTS_MODEL")
    voice = os.getenv("BELLA_TTS_VOICE")
    if not model or not voice:
        print("BELLA_TTS_MODEL / BELLA_TTS_VOICE not set — cannot generate.")
        sys.exit(1)
    url = tts_base_url() + "/audio/speech"
    print(f"Synthesizing the playback story with {model}/{voice} "
          f"({len(story.split())} words)... this can take a while.")
    with httpx.Client(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        response = client.post(url, json={
            "model": model,
            "input": story,
            "voice": voice,
            "response_format": "wav",
        })
        response.raise_for_status()
    path = playback_wav_path(out_dir)
    path.write_bytes(response.content)
    with wave.open(str(path)) as wf:
        duration = wf.getnframes() / wf.getframerate()
    print(f"Saved {path} ({duration:.0f} s).")


def run_check(out_dir: Path) -> bool:
    import httpx

    ok = True
    print("Environment check:")
    for tool in ("parec", "paplay"):
        present = shutil.which(tool) is not None
        print(f"  {tool}: {'ok' if present else 'MISSING'}")
        ok = ok and present

    try:
        with httpx.Client(timeout=3.0) as client:
            response = client.get(tts_base_url() + "/models")
        print(f"  plane ({tts_base_url()}): "
              f"{'ok' if response.status_code == 200 else f'HTTP {response.status_code}'}")
        ok = ok and response.status_code == 200
    except Exception as e:
        print(f"  plane ({tts_base_url()}): UNREACHABLE ({e})")
        ok = False

    if not out_dir.exists():
        out_dir.mkdir(parents=True)
    try:
        probe = out_dir / ".write-probe"
        probe.write_text("x")
        probe.unlink()
        print(f"  corpus dir ({out_dir}): writable")
    except Exception as e:
        print(f"  corpus dir ({out_dir}): NOT writable ({e})")
        ok = False

    story = playback_wav_path(out_dir)
    if story.exists():
        with wave.open(str(story)) as wf:
            duration = wf.getnframes() / wf.getframerate()
        print(f"  playback story: {duration:.0f} s")
    else:
        print("  playback story: absent (generate with --generate-story)")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate the environment and exit")
    parser.add_argument("--class", dest="cls", choices=sorted(CLASSES), help="scripted mode: class to record")
    parser.add_argument("--seconds", type=float, default=5.0, help="scripted mode: seconds per take")
    parser.add_argument("--count", type=int, default=1, help="scripted mode: number of takes")
    parser.add_argument("--out-dir", type=Path, default=CORPUS_DIR, help="output dir (default: the corpus)")
    parser.add_argument("--generate-story", action="store_true", help="synthesize the playback story via the plane TTS")
    parser.add_argument("--playback-file", type=Path, help="use an existing WAV as the playback story")
    parser.add_argument("--sink", help="PulseAudio sink for playback (default sink otherwise)")
    args = parser.parse_args()

    load_env()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    if args.playback_file:
        target = playback_wav_path(args.out_dir)
        if not args.playback_file.exists():
            print(f"No such file: {args.playback_file}")
            sys.exit(1)
        target.write_bytes(args.playback_file.read_bytes())
        print(f"Playback story set from {args.playback_file}.")

    if args.generate_story:
        generate_story(args.out_dir)
        return

    if args.check:
        sys.exit(0 if run_check(args.out_dir) else 1)

    if args.cls:
        record_scripted(args.cls, args.out_dir, args.seconds, args.count)
        return

    # Interactive session.
    if not playback_wav_path(args.out_dir).exists():
        answer = input("Playback story not generated yet. Generate it now? [Y/n] ")
        if answer.strip().lower() in ("", "y", "yes"):
            generate_story(args.out_dir)
        else:
            print("Note: playback classes need the story "
                  "(--generate-story or --playback-file).")

    print("\nSpike C corpus recorder. Classes:")
    for key in ("turn", "pause", "playback-silent", "playback-interrupt", "reaction"):
        taken = sum(1 for e in load_labels(args.out_dir) if e["class"] == key)
        print(f"  {key:20s} {CLASSES[key]['label']:42s} taken: {taken}")
    print("  g                    (re)generate the playback story")
    print("  q                    quit")
    while True:
        choice = input("\nClass to record (or g/q): ").strip().lower()
        if choice in ("q", "quit", ""):
            print("Done. The corpus manifest is at", MANIFEST_PATH)
            return
        if choice == "g":
            generate_story(args.out_dir)
            continue
        if choice not in CLASSES:
            print("Unknown class.")
            continue
        note = input("Optional one-line note for this take (Enter to skip): ").strip()
        record_take(choice, args.out_dir, args.sink, note)


if __name__ == "__main__":
    main()
