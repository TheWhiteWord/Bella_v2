"""Decision-model evaluation suite (Jev / qwen_audio_jev).

Evaluates the DECISION model that Bella's turn-taking pipeline
depends on, by replaying the recorded corpus
(evaluation/llm/decision_model_corpus/) through Jev and producing
the metrics that decide the EOU parameters and the stage-1 detector:

- Stage 2 (turn + pause files): simulates the recorder's silence
  handling with Jev EOU decisions at each candidate point, sweeps the
  commit threshold, and compares against the fixed 1.5 s timer —
  premature cuts on pause files, end-detection delay on turn files.
- Stage 1 (playback files): slices rolling windows, asks both
  discriminator questions, computes balanced accuracy against the
  webrtcvad-marked user speech, and sweeps trigger settings for the
  reaction false-trigger rate and interrupt delay.

Suite interface (run_eval.py) — this is the `decision_model` TYPE,
its own category, not an llm suite:
    --type decision_model --suite turn_taking            fresh run
    --type decision_model --suite turn_taking --report   HTML from
    the stored summary

Layout (same conventions as the other types):
    evaluation/decision_model/corpus/    the clips (labels, MANIFEST)
    evaluation/decision_model/results/   evaluation_results.json,
                                         evaluation_summary.json

Standalone (trials, cached decisions, plumbing self-test):
    env -u LD_LIBRARY_PATH uv run python \
        evaluation/llm/decision_model.py [--limit N] [--full-windows] \
        [--reuse] [--self-test]

The self-test uses synthetic audio and a fake decider: it validates
plumbing only, nothing about Jev (see the PH1 NOTES entry).
"""
import argparse
import asyncio
import json
import sys
import tempfile
import wave
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import webrtcvad

HERE = Path(__file__).resolve().parent
CORPUS_DIR = HERE / "corpus"
RESULTS_DIR = HERE / "results"
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT / "Bella"))

from src.inference.jev_client import decide  # noqa: E402

# --- Recorder-mirroring constants (buffered_recorder.py) ---
RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = int(RATE * FRAME_MS / 1000)
VAD_DEBOUNCE_FRAMES = 10  # 300 ms of solid speech = voice detected

# --- Simulation parameters (spec piece 2 proposals; the sweep tunes) ---
CANDIDATE_DELAY_S = 0.4
POLL_INTERVAL_S = 0.4
FORCE_CEILING_S = 5.0
TIMER_S = 1.5  # BELLA_TURN_SILENCE default — the baseline
EOU_TAIL_S = 8.0  # context bound [J]
EOU_THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7]

QUESTIONS = {
    "eou": "Has the speaker finished their current conversational turn?",
    "vad": "Is anyone speaking in this audio?",
    "turnseek": "Is the speaker trying to interrupt and take the turn?",
}

# (window_seconds, hop_seconds); "full" adds a finer-hop config.
WINDOW_CONFIGS = [(1.0, 0.5), (1.5, 0.5), (2.0, 0.5)]
WINDOW_CONFIGS_FULL = WINDOW_CONFIGS + [(1.5, 0.3)]
TRIGGER_THRESHOLDS = [0.5, 0.6, 0.7, 0.8, 0.9]
TRIGGER_CONSECUTIVE = [1, 2]

# A window counts as user-speech if this many voice frames fall inside
# it (stray single frames at aggressiveness 3 are not user speech).
WINDOW_TRUTH_MIN_FRAMES = 3

TURN_CLASSES = ("turn", "pause")
PLAYBACK_CLASSES = ("playback-silent", "playback-interrupt", "reaction")


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as wf:
        assert wf.getframerate() == RATE, f"{path.name}: expected {RATE} Hz"
        assert wf.getnchannels() == 1, f"{path.name}: expected mono"
        assert wf.getsampwidth() == 2, f"{path.name}: expected int16"
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)


def vad_frame_mask(audio: np.ndarray) -> np.ndarray:
    """Per-30 ms frame voice flags (webrtcvad aggressiveness 3, the app's)."""
    vad = webrtcvad.Vad(3)
    flags = np.zeros(len(audio) // FRAME_SAMPLES, dtype=bool)
    for i in range(len(audio) // FRAME_SAMPLES):
        frame = audio[i * FRAME_SAMPLES:(i + 1) * FRAME_SAMPLES]
        if frame.max(initial=0) == 0 and frame.min(initial=0) == 0:
            continue  # all-zero frames: skip the VAD quirk entirely
        try:
            flags[i] = vad.is_speech(frame.tobytes(), RATE)
        except Exception:
            flags[i] = False
    return flags


def speech_periods(flags: np.ndarray):
    """Debounced speech periods [(start_s, end_s)] — the app's rule:
    10 consecutive voice frames (300 ms) mark speech; a period ends at
    the last voice frame of its run."""
    periods = []
    run_start = None
    for i, flag in enumerate(flags):
        if flag:
            if run_start is None:
                run_start = i
        else:
            if run_start is not None:
                if i - run_start >= VAD_DEBOUNCE_FRAMES:
                    periods.append((run_start * FRAME_MS / 1000,
                                     i * FRAME_MS / 1000))
                run_start = None
    if run_start is not None and len(flags) - run_start >= VAD_DEBOUNCE_FRAMES:
        periods.append((run_start * FRAME_MS / 1000,
                        len(flags) * FRAME_MS / 1000))
    return periods


def candidate_gaps(periods, duration_s):
    """Silence gaps that follow a speech period — the EOU candidates.
    [(gap_start, gap_end, is_final)] — the final gap is the tail after
    the last speech."""
    gaps = []
    for i, (start, end) in enumerate(periods):
        next_start = periods[i + 1][0] if i + 1 < len(periods) else duration_s
        gaps.append((end, next_start, i + 1 == len(periods)))
    return gaps


def slice_audio(audio: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    return audio[int(start_s * RATE):int(end_s * RATE)]


async def collect_eou_points(audio, gaps, ask, limit) -> list:
    """One Jev EOU decision per poll point, collected ONCE per file so
    the threshold sweep replays cached values instead of re-querying."""
    points = []
    for gap_idx, (gap_start, gap_end, is_final) in enumerate(gaps):
        t = gap_start + CANDIDATE_DELAY_S
        while t < gap_end and t <= gap_start + FORCE_CEILING_S:
            if limit and len(points) >= limit:
                return points
            tail = slice_audio(audio, max(0.0, t - EOU_TAIL_S), t)
            decision = await ask(tail, QUESTIONS["eou"])
            points.append({"gap": gap_idx, "t": round(t, 3),
                           "p": decision.p_true, "wall_ms": decision.wall_ms})
            t += POLL_INTERVAL_S
    return points


def replay_eou(points, gaps, threshold) -> dict:
    """Offline threshold replay over the cached points.

    Returns premature (committed in a non-final gap), committed,
    delay_s (commit time - last speech end; force commits use the
    ceiling) and no_commit (recording ended before any commit).
    """
    by_gap = {}
    for point in points:
        by_gap.setdefault(point["gap"], []).append(point)
    for idx in by_gap:
        by_gap[idx].sort(key=lambda p: p["t"])
    last_period_end = gaps[-1][0] if gaps else None
    if last_period_end is None:
        return {"committed": False, "premature": False, "delay_s": None,
                "forced": False, "no_commit": True}

    for gap_idx, (gap_start, gap_end, is_final) in enumerate(gaps):
        for point in by_gap.get(gap_idx, []):
            if point["p"] >= threshold:
                if not is_final:
                    return {"committed": True, "premature": True,
                            "delay_s": None, "forced": False,
                            "no_commit": False}
                return {"committed": True, "premature": False,
                        "delay_s": round(point["t"] - last_period_end, 3),
                        "forced": False, "no_commit": False}
        if gap_end - gap_start >= FORCE_CEILING_S:
            # Ceiling force-commit (production behavior: never hang).
            if not is_final:
                return {"committed": True, "premature": True,
                        "delay_s": None, "forced": True, "no_commit": False}
            return {"committed": True, "premature": False,
                    "delay_s": round(gap_start + FORCE_CEILING_S
                                     - last_period_end, 3),
                    "forced": True, "no_commit": False}
    return {"committed": False, "premature": False, "delay_s": None,
            "forced": False, "no_commit": True}


def replay_timer(gaps) -> dict:
    """The fixed BELLA_TURN_SILENCE baseline on the same gaps."""
    if not gaps:
        return {"committed": False, "premature": False, "delay_s": None,
                "forced": False, "no_commit": True}
    last_period_end = gaps[-1][0]
    for gap_start, gap_end, is_final in gaps:
        if gap_end - gap_start >= TIMER_S:
            if not is_final:
                return {"committed": True, "premature": True,
                        "delay_s": None, "forced": False,
                        "no_commit": False}
            return {"committed": True, "premature": False,
                    "delay_s": round(gap_start + TIMER_S - last_period_end, 3),
                    "forced": False, "no_commit": False}
    return {"committed": False, "premature": False, "delay_s": None,
            "forced": False, "no_commit": True}


def window_truth(flags, start_s, end_s) -> bool:
    start_frame = int(start_s * 1000 / FRAME_MS)
    end_frame = int(end_s * 1000 / FRAME_MS)
    return int(flags[start_frame:end_frame].sum()) >= WINDOW_TRUTH_MIN_FRAMES


async def collect_windows(audio, flags, window_configs, ask, limit,
                          counter) -> list:
    """Rolling windows with both questions' cached decisions."""
    duration_s = len(audio) / RATE
    windows = []
    for length_s, hop_s in window_configs:
        t = 0.0
        while t + length_s <= duration_s:
            if limit and counter[0] >= limit:
                return windows
            wav = slice_audio(audio, t, t + length_s)
            truth = window_truth(flags, t, t + length_s)
            counter[0] += 2  # both questions
            vad = await ask(wav, QUESTIONS["vad"])
            turnseek = await ask(wav, QUESTIONS["turnseek"])
            windows.append({
                "length_s": length_s, "hop_s": hop_s, "start_s": round(t, 3),
                "speech": truth,
                "p_vad": vad.p_true, "p_turnseek": turnseek.p_true,
            })
            t += hop_s
            if counter[0] % 100 < 2:
                print(f"    ... {counter[0]} decisions so far", flush=True)
    return windows


def balanced_accuracy(windows, question_key, threshold) -> float:
    tp = sum(1 for w in windows if w["speech"] and w[question_key] >= threshold)
    fn = sum(1 for w in windows if w["speech"] and w[question_key] < threshold)
    tn = sum(1 for w in windows if not w["speech"] and w[question_key] < threshold)
    fp = sum(1 for w in windows if not w["speech"] and w[question_key] >= threshold)
    if tp + fn == 0 or tn + fp == 0:
        return 0.0
    return ((tp / (tp + fn)) + (tn / (tn + fp))) / 2


def trigger_replay(windows, question_key, threshold, consecutive) -> dict:
    """Walk one file's windows; fire when N consecutive windows clear
    the threshold. Returns whether it fired and when."""
    run = 0
    for w in sorted(windows, key=lambda x: x["start_s"]):
        if w[question_key] >= threshold:
            run += 1
            if run >= consecutive:
                return {"fired": True, "t": w["start_s"] + w["length_s"]}
        else:
            run = 0
    return {"fired": False, "t": None}


def median(values) -> float:
    values = sorted(v for v in values if v is not None)
    return round(float(np.median(values)), 3) if values else None


def choose_best_trigger(playback_files) -> dict:
    """Rank trigger configs: zero silent false-fires first, then lowest
    reaction false-fire rate, then full interrupt detection, then the
    fastest interrupt delay. Returns the best per question."""
    best = {}
    for question in ("p_vad", "p_turnseek"):
        configs = []
        for length_s, hop_s in set((w["length_s"], w["hop_s"])
                                   for f in playback_files
                                   for w in f["windows"]):
            for threshold in TRIGGER_THRESHOLDS:
                for consecutive in TRIGGER_CONSECUTIVE:
                    row = {"length_s": length_s, "hop_s": hop_s,
                           "threshold": threshold, "consecutive": consecutive,
                           "silent_false": 0, "silent_total": 0,
                           "reaction_false": 0, "reaction_total": 0,
                           "interrupt_detected": 0, "interrupt_total": 0,
                           "interrupt_delays": []}
                    for f in playback_files:
                        wins = [w for w in f["windows"]
                                if (w["length_s"], w["hop_s"]) == (length_s, hop_s)]
                        result = trigger_replay(wins, question, threshold,
                                                consecutive)
                        if f["class"] == "playback-silent":
                            row["silent_total"] += 1
                            row["silent_false"] += 1 if result["fired"] else 0
                        elif f["class"] == "reaction":
                            row["reaction_total"] += 1
                            row["reaction_false"] += 1 if result["fired"] else 0
                        elif f["class"] == "playback-interrupt":
                            row["interrupt_total"] += 1
                            if result["fired"] and f["first_speech_s"] is not None:
                                row["interrupt_detected"] += 1
                                row["interrupt_delays"].append(
                                    result["t"] - f["first_speech_s"])
                            elif result["fired"]:
                                row["interrupt_detected"] += 1
                    configs.append(row)
        configs.sort(key=lambda r: (
            r["silent_false"], r["reaction_false"],
            -r["interrupt_detected"], median(r["interrupt_delays"]) or 1e9))
        best[question] = configs
    return best


def print_stage2(stage2_files) -> dict:
    """Sweep table over turn + pause files, plus the timer baseline."""
    turn_files = [f for f in stage2_files if f["class"] == "turn"]
    pause_files = [f for f in stage2_files if f["class"] == "pause"]
    print("\n=== Stage 2: EOU vs fixed timer ===")
    sweep = []
    for threshold in EOU_THRESHOLDS:
        premature = sum(replay_eou(f["points"], f["gaps"], threshold)["premature"]
                        for f in pause_files)
        delays = [replay_eou(f["points"], f["gaps"], threshold)["delay_s"]
                  for f in turn_files]
        committed = sum(replay_eou(f["points"], f["gaps"], threshold)["committed"]
                        for f in turn_files)
        sweep.append({"threshold": threshold,
                      "premature_cuts": premature,
                      "premature_total": len(pause_files),
                      "median_delay_s": median(delays),
                      "turn_committed": committed,
                      "turn_total": len(turn_files)})
    timer_prema = sum(replay_timer(f["gaps"])["premature"] for f in pause_files)
    timer_delays = [replay_timer(f["gaps"])["delay_s"] for f in turn_files]
    timer_committed = sum(replay_timer(f["gaps"])["committed"] for f in turn_files)
    baseline = {"threshold": "timer 1.5 s",
                "premature_cuts": timer_prema,
                "premature_total": len(pause_files),
                "median_delay_s": median(timer_delays),
                "turn_committed": timer_committed,
                "turn_total": len(turn_files)}

    print(f"  {'threshold':<14} {'premature':>12} {'med delay':>10} "
          f"{'committed':>10}")
    for row in sweep + [baseline]:
        print(f"  {str(row['threshold']):<14} "
              f"{row['premature_cuts']:>6}/{row['premature_total']:<5} "
              f"{str(row['median_delay_s']):>10} "
              f"{row['turn_committed']:>6}/{row['turn_total']:<3}")
    return {"sweep": sweep, "baseline": baseline}


def print_stage1(playback_files) -> dict:
    print("\n=== Stage 1: rolling windows ===")
    all_windows = [w for f in playback_files for w in f["windows"]]
    accuracy = {}
    for question, label in (("p_vad", "plain VAD question"),
                            ("p_turnseek", "turn-seeking question")):
        best_ba, best_cfg = 0.0, None
        for length_s, hop_s in set((w["length_s"], w["hop_s"])
                                   for w in all_windows):
            wins = [w for w in all_windows
                    if (w["length_s"], w["hop_s"]) == (length_s, hop_s)]
            for threshold in TRIGGER_THRESHOLDS:
                ba = balanced_accuracy(wins, question, threshold)
                if ba > best_ba:
                    best_ba, best_cfg = ba, (length_s, hop_s, threshold)
        accuracy[question] = {"best_balanced_accuracy": round(best_ba, 3),
                              "at": best_cfg}
        print(f"  {label}: best balanced accuracy {best_ba:.3f} "
              f"at (window {best_cfg[0]}s, hop {best_cfg[1]}s, "
              f"threshold {best_cfg[2]})  [bar: >= 0.90]")

    best = choose_best_trigger(playback_files)
    trigger_best = {}
    for question, label in (("p_vad", "plain VAD question"),
                            ("p_turnseek", "turn-seeking question")):
        configs = best[question]
        top = configs[0] if configs else None
        if top:
            trigger_best[question] = top
            print(f"\n  Best trigger with {label}: "
                  f"window {top['length_s']}s hop {top['hop_s']}s "
                  f"threshold {top['threshold']} "
                  f"consecutive {top['consecutive']}")
            print(f"    silent false-fires: {top['silent_false']}/"
                  f"{top['silent_total']}; reaction false-fires: "
                  f"{top['reaction_false']}/{top['reaction_total']}; "
                  f"interrupts detected: {top['interrupt_detected']}/"
                  f"{top['interrupt_total']}; median interrupt delay "
                  f"{median(top['interrupt_delays'])}s")
    return {"accuracy": accuracy, "trigger_best": trigger_best}


def load_corpus(out_dir: Path):
    labels_path = out_dir / "labels.json"
    if not labels_path.exists():
        print(f"No corpus labels at {labels_path}. Record first.")
        sys.exit(1)
    labels = json.loads(labels_path.read_text())
    files = []
    for entry in labels:
        path = out_dir / entry["file"]
        if not path.exists():
            print(f"  Skipping {entry['file']}: missing")
            continue
        files.append({"name": entry["file"], "class": entry["class"],
                      "note": entry.get("note", ""), "path": path})
    return files


async def evaluate(corpus_dir: Path, results_dir: Path,
                   window_configs, limit, reuse) -> dict:
    results_path = results_dir / "evaluation_results.json"
    corpus = load_corpus(corpus_dir)
    stage2_files = [f for f in corpus if f["class"] in TURN_CLASSES]
    playback_files = [f for f in corpus if f["class"] in PLAYBACK_CLASSES]
    print(f"Corpus: {len(corpus)} takes "
          f"({len(stage2_files)} stage-2, {len(playback_files)} stage-1)")

    cached = None
    if reuse and results_path.exists():
        cached = json.loads(results_path.read_text())
        print("Reusing cached decisions from evaluation_results.json")

    counter = [0]
    for f in stage2_files + playback_files:
        if cached and f["name"] in cached["files"]:
            f.update(cached["files"][f["name"]])
            continue
        audio = read_wav(f["path"])
        flags = vad_frame_mask(audio)
        if f["class"] in TURN_CLASSES:
            f["gaps"] = candidate_gaps(speech_periods(flags),
                                       len(audio) / RATE)
            f["points"] = await collect_eou_points(audio, f["gaps"],
                                                   decide, limit)
            print(f"  {f['name']}: {len(f['points'])} EOU polls "
                  f"over {len(f['gaps'])} gaps")
        else:
            periods = speech_periods(flags)
            f["first_speech_s"] = (periods[0][0] if periods else None)
            f["windows"] = await collect_windows(audio, flags,
                                                 window_configs, decide,
                                                 limit, counter)
            print(f"  {f['name']}: {len(f['windows'])} windows "
                  f"({counter[0]} decisions total)")

    stage2 = print_stage2(stage2_files)
    stage1 = print_stage1(playback_files) if playback_files else {}

    summary = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage2": stage2,
        "stage1": stage1,
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "evaluation_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n")
    if not cached:
        results = {"generated": summary["generated"],
                   "files": {f["name"]: {key: f[key] for key in
                                         ("gaps", "points", "windows",
                                          "first_speech_s") if key in f}
                             for f in stage2_files + playback_files}}
        results_path.write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nSummary: {results_dir / 'evaluation_summary.json'}")
    return summary


async def fake_decide(audio, question, **kwargs):
    """Energy-based stand-in for the self-test — plumbing only.
    EOU judgments use the LAST 0.5 s (recent quiet = finished); the
    speaking questions use the whole window's energy."""
    class D:
        pass
    def energy(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) / 32768.0
    d = D()
    if "finished" in question:
        recent = audio[-min(len(audio), int(0.5 * RATE)):]
        d.p_true = round(1.0 - min(1.0, energy(recent) * 20), 3)
    else:
        d.p_true = round(min(1.0, energy(audio) * 20), 3)
    d.wall_ms = 0.1
    return d


def synth_take(out_dir: Path, name: str, segments) -> Path:
    parts = []
    for kind, seconds in segments:
        n = int(RATE * seconds)
        if kind == "speech":
            # 6 Hz-modulated, formant-shaped noise: deterministic and
            # solidly voice-rated by webrtcvad at aggressiveness 3
            # (66/66 frames, full runs) — the plumbing test needs
            # periods that match segments exactly.
            n_samples = n
            rng = np.random.default_rng(3)
            t = np.arange(n_samples) / RATE
            x = rng.standard_normal(n_samples)
            for freq in (500, 1500, 2500):
                kernel = (np.exp(-np.arange(80) / 8.0)
                          * np.cos(2 * np.pi * freq * np.arange(80) / RATE))
                x = x + 0.5 * np.convolve(x, kernel, mode="same")
            x = x / np.max(np.abs(x))
            env = 1 - 0.4 * (1 + np.sin(2 * np.pi * 6 * t))
            parts.append((9000 * x * env).astype(np.int16))
        else:
            parts.append(np.zeros(n, dtype=np.int16))
    audio = np.concatenate(parts)
    path = out_dir / name
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(audio.tobytes())
    return path


def self_test() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp)
        spec = [
            ("turn_001.wav", "turn",
             [("silence", 1), ("speech", 2), ("silence", 3)]),
            ("turn_002.wav", "turn",
             [("silence", 1), ("speech", 1.5), ("silence", 3)]),
            ("pause_001.wav", "pause",
             [("silence", 1), ("speech", 1.5), ("silence", 2.5),
              ("speech", 1.5), ("silence", 3)]),
            ("pause_002.wav", "pause",
             [("silence", 1), ("speech", 1.5), ("silence", 2.0),
              ("speech", 1.5), ("silence", 3)]),
            ("playback_silent_001.wav", "playback-silent",
             [("silence", 6)]),
            ("playback_silent_002.wav", "playback-silent",
             [("silence", 6)]),
            ("playback_interrupt_001.wav", "playback-interrupt",
             [("silence", 2), ("speech", 2), ("silence", 2)]),
            ("reaction_001.wav", "reaction",
             [("silence", 2), ("speech", 0.4), ("silence", 2),
              ("speech", 0.4), ("silence", 2)]),
        ]
        labels = []
        for name, cls, segments in spec:
            synth_take(out_dir, name, segments)
            labels.append({"file": name, "class": cls, "note": "self-test",
                           "recorded": "now"})
        (out_dir / "labels.json").write_text(json.dumps(labels))

        global decide
        original = decide
        decide = fake_decide
        try:
            summary = asyncio.run(evaluate(out_dir, out_dir,
                                           WINDOW_CONFIGS,
                                           limit=None, reuse=False))
        finally:
            decide = original

        stage2 = summary["stage2"]
        # The fake decider's quiet-gap -> "finished" semantics commit in
        # mid-sentence gaps at every threshold — expected for a fake.
        # The assertions below check MECHANICS, not Jev behavior.
        assert stage2["baseline"]["premature_cuts"] == 2, (
            "timer must cut both synthetic pause files (2.0/2.5 s gaps)")
        assert stage2["baseline"]["median_delay_s"] == 1.5, (
            "timer commits at silence+1.5 s on the synthetic turns")
        assert len(stage2["sweep"]) == len(EOU_THRESHOLDS)
        for row in stage2["sweep"]:
            assert 0 <= row["premature_cuts"] <= 2
            assert row["turn_committed"] == 2, (
                "the fake always commits the synthetic turns")
        assert stage1_ok(summary), "stage-1 metrics present"
    print("\nSelf-test OK: pipeline runs end to end "
          "(synthetic audio — no Jev claims).")


def stage1_ok(summary) -> bool:
    stage1 = summary.get("stage1") or {}
    acc = stage1.get("accuracy") or {}
    return bool(acc.get("p_vad") and acc.get("p_turnseek"))


async def run(args) -> dict:
    """Suite entry: replay the whole corpus through Jev with fresh
    decisions and rewrite the summary. The standalone CLI offers
    --reuse / --limit / --full-windows for trial runs."""
    print(f"\n==== [decision_model/turn_taking] corpus at {CORPUS_DIR}")
    return await evaluate(CORPUS_DIR, RESULTS_DIR, WINDOW_CONFIGS,
                          limit=None, reuse=False)


def report(args) -> int:
    """Deterministic HTML report from the stored evaluation summary
    -> evaluation/human_result/decision_model.html."""
    import html as H
    import sys
    sys.path.insert(0, str(HERE.parent / "llm"))  # shared report style
    from report_style import REPORT_CSS, human_dir

    summary_path = RESULTS_DIR / "evaluation_summary.json"
    if not summary_path.exists():
        print(f"no evaluation summary at {summary_path} — run first")
        return 1
    doc = json.loads(summary_path.read_text())

    def fmt(v):
        return "—" if v is None else str(v)

    page = ["<h1>Decision model evaluation (Jev)</h1>",
            "<p class='sub'>turn-taking decisions replayed over the "
            "recorded corpus — machine facts, no opinions; the corpus "
            "manifest is at evaluation/decision_model/corpus/"
            "MANIFEST.md</p>"]

    # stage 2: EOU vs fixed timer
    st2 = doc.get("stage2", {})
    page += ["<h2>Stage 2 — end-of-turn vs fixed timer</h2>",
             "<table class='units'>",
             "<tr><th>threshold</th><th>premature cuts (pause)</th>"
             "<th>median delay (turn)</th><th>turns committed</th></tr>"]
    rows = list(st2.get("sweep", [])) + [st2.get("baseline", {})]
    for row in rows:
        if not row:
            continue
        page.append(
            f"<tr><td>{fmt(row.get('threshold'))}</td>"
            f"<td>{row.get('premature_cuts')}/"
            f"{row.get('premature_total')}</td>"
            f"<td>{fmt(row.get('median_delay_s'))} s</td>"
            f"<td>{row.get('turn_committed')}/{row.get('turn_total')}"
            "</td></tr>")
    page.append("</table>")

    # stage 1: window accuracy + best trigger
    st1 = doc.get("stage1", {})
    acc = st1.get("accuracy", {})
    if acc:
        page += ["<h2>Stage 1 — rolling windows</h2>",
                 "<table class='units'>",
                 "<tr><th>question</th><th>best balanced accuracy</th>"
                 "<th>at (window s, hop s, threshold)</th></tr>"]
        for q, label in (("p_vad", "plain VAD question"),
                         ("p_turnseek", "turn-seeking question")):
            row = acc.get(q)
            if not row:
                continue
            at = row.get("at")
            at_txt = "—" if not at else ", ".join(str(x) for x in at)
            page.append(f"<tr><td>{label}</td>"
                        f"<td>{row.get('best_balanced_accuracy')}</td>"
                        f"<td>{at_txt}</td></tr>")
        page.append("</table>")

        trig = st1.get("trigger_best", {})
        if trig:
            page += ["<h2>Stage 1 — best trigger settings</h2>",
                     "<table class='units'>",
                     "<tr><th>question</th><th>window</th><th>hop</th>"
                     "<th>threshold</th><th>consecutive</th>"
                     "<th>silent false-fires</th><th>reaction false-fires"
                     "</th><th>interrupts detected</th>"
                     "<th>median interrupt delay</th></tr>"]
            for q, label in (("p_vad", "plain VAD question"),
                             ("p_turnseek", "turn-seeking question")):
                row = trig.get(q)
                if not row:
                    continue
                delays = row.get("interrupt_delays") or [None]
                delays = sorted(d for d in delays if d is not None)
                med = delays[len(delays) // 2] if delays else None
                page.append(
                    f"<tr><td>{label}</td>"
                    f"<td>{row.get('length_s')} s</td>"
                    f"<td>{row.get('hop_s')} s</td>"
                    f"<td>{row.get('threshold')}</td>"
                    f"<td>{row.get('consecutive')}</td>"
                    f"<td>{row.get('silent_false')}/"
                    f"{row.get('silent_total')}</td>"
                    f"<td>{row.get('reaction_false')}/"
                    f"{row.get('reaction_total')}</td>"
                    f"<td>{row.get('interrupt_detected')}/"
                    f"{row.get('interrupt_total')}</td>"
                    f"<td>{fmt(med)} s</td></tr>")
            page.append("</table>")

    page += ["<h2>What is measured</h2>",
             "<ul class='assessment'>",
             "<li><b>stage 2</b> turn and pause takes: Jev EOU "
             "decisions polled at each silence-gap candidate (0.4 s "
             "delay, 0.4 s interval, 8 s context tail, 5 s force "
             "ceiling), threshold swept 0.3-0.7 — premature cuts on "
             "pause files vs median commit delay on turn files, "
             "against the fixed 1.5 s timer baseline "
             "(BELLA_TURN_SILENCE)</li>",
             "<li><b>stage 1 accuracy</b> rolling windows over the "
             "playback takes: balanced accuracy of Jev's answers "
             "(is anyone speaking / is the speaker trying to take "
             "the turn) against webrtcvad-marked user speech</li>",
             "<li><b>stage 1 trigger</b> trigger replay over the "
             "windows: silent false-fires, reaction false-fires, "
             "interrupt detection and delay — ranked zero silent "
             "false-fires first</li>",
             "<li><b>corpus</b> 40 recorded takes in 5 classes "
             "(turn, pause, playback-silent, playback-interrupt, "
             "reaction) — see MANIFEST.md; audio is local-only</li>",
             "</ul>",
             f"<p class='sub'>generated {H.escape(str(doc.get('generated')))}"
             "</p>"]

    out = ("<html><head><meta charset='utf-8'>"
           "<style>" + REPORT_CSS + "</style></head><body>"
           + "".join(page) + "</body></html>")
    out_dir = human_dir(HERE)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "decision_model.html"
    out_path.write_text(out)
    print(f"== decision_model report -> {out_path}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, help="cap decisions per run (trial runs)")
    parser.add_argument("--full-windows", action="store_true",
                        help="add the finer-hop window config (more decisions)")
    parser.add_argument("--reuse", action="store_true",
                        help="reuse cached decisions from a previous run")
    parser.add_argument("--out-dir", type=Path, default=RESULTS_DIR,
                        help="results dir (the corpus is fixed)")
    parser.add_argument("--self-test", action="store_true",
                        help="synthetic plumbing test (no plane, no claims)")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        return

    window_configs = WINDOW_CONFIGS_FULL if args.full_windows else WINDOW_CONFIGS
    asyncio.run(evaluate(CORPUS_DIR, args.out_dir, window_configs,
                         args.limit, args.reuse))


if __name__ == "__main__":
    main()
