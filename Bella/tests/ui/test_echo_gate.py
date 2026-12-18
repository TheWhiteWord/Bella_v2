"""EchoGateCore: separates the user's voice from echo of her output."""
import numpy as np
import pytest

from echo_gate import EchoGateCore, WIN

SR = 48000


def speech_like(dur, f0, seed):
    """Formant-ish buzz with a syllabic envelope — stands in for a voice."""
    r = np.random.default_rng(seed)
    t = np.arange(int(dur * SR)) / SR
    sig = np.zeros_like(t)
    for f, a in [(f0, 1.0), (f0 * 2.7, 0.5), (f0 * 5.1, 0.25)]:
        sig += a * np.sin(2 * np.pi * f * t + r.uniform(0, 6))
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 4 * t + r.uniform(0, 6))
    env *= 0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t + r.uniform(0, 6)) ** 2
    return (sig * env * 0.2).astype(np.float32)


def echo_path(x, delay_s=0.037, gain=0.35, seed=7):
    """Delay + attenuation + early reflections + a reverb tail."""
    rng = np.random.default_rng(seed)
    d = int(delay_s * SR)
    y = np.zeros(len(x) + SR // 2, dtype=np.float32)
    y[d:d + len(x)] += gain * x
    for dt, g in [(0.011, 0.12), (0.023, 0.08), (0.041, 0.05)]:
        dd = d + int(dt * SR)
        y[dd:dd + len(x)] += g * x
    ir_len = int(0.25 * SR)
    ir = rng.normal(0, 1, ir_len) * np.exp(-np.arange(ir_len) / (0.06 * SR))
    ir /= np.abs(ir).sum() / 8
    wet = np.convolve(x, ir)[:len(y)]
    y[:len(wet)] += 0.05 * wet
    return y


def run_gate(core, out, mic, seconds, hop=1024):
    """Feed both signals chunk-wise, analyzing on a 30 ms timer cadence."""
    n = int(seconds * SR)
    t = 0.0
    gain = 1.0
    for start in range(0, n - hop, hop):
        core.push_output(out[start:start + hop])
        core.push_mic(mic[start:start + hop])
        t += hop / SR
        if abs(t % 0.03) < hop / SR:      # ~30 ms analysis cadence
            gain, _ = core.analyze(t)
    return gain


def scene(user_starts=None, delay_s=0.037, her_dur=3.0, total=3.5,
         mic_advance_s=0.0):
    """Her voice, its echo at the mic, and optionally the user over it.

    ``mic_advance_s`` shifts the whole mic buffer earlier — simulating a
    mic capture stream whose latency puts it ahead of the output stream
    (net echo lag = delay_s - mic_advance_s, possibly negative)."""
    her = speech_like(her_dur, 180, 1)
    out = np.zeros(int(total * SR), dtype=np.float32)
    out[:len(her)] = her
    mic = echo_path(her, delay_s=delay_s)[:len(out)]
    if mic_advance_s > 0:
        adv = int(mic_advance_s * SR)
        mic = np.concatenate([mic[adv:], np.zeros(adv, dtype=np.float32)])
    if user_starts is not None:
        u = speech_like(total - user_starts, 240, 2)
        i = int(user_starts * SR)
        mic[i:i + len(u)] += u[:len(mic) - i]
    mic += np.random.default_rng(3).normal(0, 0.002, len(mic)).astype(np.float32)
    return out, mic


def test_warmup_stays_open_without_history():
    core = EchoGateCore(SR)
    gain, _ = core.analyze(0.0)
    assert gain == 1.0


def test_echo_only_shuts_the_user_channel():
    out, mic = scene()                       # her voice, no user
    core = EchoGateCore(SR)
    gain = run_gate(core, out, mic, 3.0)
    assert gain < 0.25, f"echo should mute the user channel, gain={gain}"


def test_user_over_her_opens_the_channel():
    out, mic = scene(user_starts=1.5)
    core = EchoGateCore(SR)
    run_gate(core, out, mic, 1.5)            # echo only so far: shut
    gain, _ = core.analyze(1.5)
    assert gain < 0.35
    gain = run_gate(core, out, mic, 3.4)     # user talks over her
    assert gain > 0.6, f"user should open the channel, gain={gain}"


def test_her_silence_opens_the_channel_unconditionally():
    out, mic = scene(her_dur=1.0, total=3.0)  # she stops at 1.0 s
    core = EchoGateCore(SR)
    gain = run_gate(core, out, mic, 2.5)
    assert gain > 0.9, f"no output -> nothing to echo, gain={gain}"


def test_negative_lag_echo_is_still_detected():
    """The mic stream running AHEAD of the output stream (independent
    capture latencies) must not hide the echo."""
    out, mic = scene(mic_advance_s=0.077)    # net echo lag = 0.037 - 0.077 < 0
    core = EchoGateCore(SR)
    gain = run_gate(core, out, mic, 3.0)
    assert gain < 0.25, f"negative-lag echo should mute, gain={gain}"


def test_silent_mic_keeps_gain_without_crashing():
    out, _ = scene()
    core = EchoGateCore(SR)
    silent = np.zeros(len(out), dtype=np.float32)
    gain = run_gate(core, out, silent, 2.0)
    assert 0.0 <= gain <= 1.0
