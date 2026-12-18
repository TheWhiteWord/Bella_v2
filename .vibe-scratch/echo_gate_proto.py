"""Prototype: can a cross-correlation coherence gate separate echo from user?

Synthetic scene: her voice (output) -> echo path (delay + attenuation +
early reflections + reverb tail) -> mic, plus the user's voice overlapping
halfway through.  The gate sees only the two raw signals and must output
gain ~0 while it is only echo, gain ~1 once the user joins.
"""
import numpy as np

SR = 48000
rng = np.random.default_rng(7)


def speech_like(dur, f0, seed):
    """Formant-ish buzz with a syllabic envelope — stands in for a voice."""
    r = np.random.default_rng(seed)
    t = np.arange(int(dur * SR)) / SR
    sig = np.zeros_like(t)
    for k, (f, a) in enumerate([(f0, 1.0), (f0 * 2.7, 0.5), (f0 * 5.1, 0.25)]):
        sig += a * np.sin(2 * np.pi * f * t + r.uniform(0, 6))
    # syllabic amplitude modulation ~4 Hz with jitter
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 4 * t + r.uniform(0, 6))
    env *= 0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t + r.uniform(0, 6)) ** 2
    return sig * env * 0.2


def echo_path(x, delay_s=0.037, gain=0.35):
    """Delay + direct attenuation + a few early reflections + reverb tail."""
    d = int(delay_s * SR)
    y = np.zeros(len(x) + SR // 2)
    y[d:d + len(x)] += gain * x
    for dt, g in [(0.011, 0.12), (0.023, 0.08), (0.041, 0.05)]:
        dd = d + int(dt * SR)
        y[dd:dd + len(x)] += g * x
    # reverb: convolve with a short decaying noise IR
    ir_len = int(0.25 * SR)
    ir = rng.normal(0, 1, ir_len) * np.exp(-np.arange(ir_len) / (0.06 * SR))
    ir /= np.abs(ir).sum() / 8
    wet = np.convolve(x, ir)[:len(y)]
    y[:len(wet)] += 0.05 * wet
    return y


# --- scene: her voice 0-3s, user joins at 1.5s and talks over her ---------
her = speech_like(3.0, 180, 1)
out = np.zeros(int(3.5 * SR))
out[:len(her)] = her
user = np.zeros(len(out))
u = speech_like(1.5, 240, 2)
user[int(1.5 * SR):int(1.5 * SR) + len(u)] = u

mic = echo_path(her)[:len(out)] + user + rng.normal(0, 0.002, len(out))

# --- the gate --------------------------------------------------------------
WIN = 4096           # analysis window (85 ms)
MAX_DELAY = int(0.150 * SR)
HOP = 1024


def coherence(mic_w, out_hist):
    """Max normalized correlation of mic_w against out_hist over echo delays.

    mic_w covers [now-W, now]; at echo delay d the aligning output segment
    is out[now-W-d, now-d].  rho in [0,1] by Cauchy-Schwarz; when the mic
    is echo-dominated rho -> ~1, when the user dominates it drops in
    proportion to the user's share of the mic energy.
    """
    H, W = len(out_hist), len(mic_w)
    e_mic = np.sqrt(np.sum(mic_w ** 2)) + 1e-12
    best, best_d = 0.0, 0
    for d in range(0, MAX_DELAY + 1, 32):
        seg = out_hist[H - W - d:H - d]
        if len(seg) < W:
            continue
        e_out = np.sqrt(np.sum(seg ** 2)) + 1e-12
        rho = abs(np.dot(mic_w, seg)) / (e_mic * e_out)
        if rho > best:
            best, best_d = rho, d
    for d in range(max(0, best_d - 32), min(MAX_DELAY, best_d + 32) + 1):
        seg = out_hist[H - W - d:H - d]
        if len(seg) < W:
            continue
        e_out = np.sqrt(np.sum(seg ** 2)) + 1e-12
        best = max(best, abs(np.dot(mic_w, seg)) / (e_mic * e_out))
    return best


out_hist = np.zeros(0)
gains = []
times = []
rhos = []
g = 1.0
for start in range(0, len(mic) - WIN, HOP):
    mic_w = mic[start:start + WIN]
    out_w = out[start:start + WIN]
    out_hist = np.concatenate([out_hist, out_w])[-SR:]      # 1 s history
    if np.sqrt(np.sum(out_w ** 2)) < 1e-4:                  # she is silent
        target = 1.0
        rho = 0.0
    else:
        rho = coherence(mic_w, out_hist)
        target = float(np.clip((0.75 - rho) / (0.75 - 0.45), 0.0, 1.0))
    # asymmetric smoothing: fast attack (user appears), slow release
    tau = 0.08 if target > g else 0.40
    g += (target - g) * min(1.0, (HOP / SR) / tau)
    gains.append(g)
    rhos.append(rho)
    times.append(start / SR)

for t, g, rho in zip(times, gains, rhos):
    bar = "#" * int(g * 40)
    print(f"t={t:5.2f}s rho={rho:.2f} gain={g:.2f} {bar}")
