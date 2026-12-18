"""Frequency-band energies for the spectrum-pond theme (Qt-free, numpy only)."""
from __future__ import annotations

import numpy as np

N_BANDS = 6
LOW_HZ = 120.0
HIGH_HZ = 5500.0


def band_edges(n: int = N_BANDS, lo: float = LOW_HZ, hi: float = HIGH_HZ) -> np.ndarray:
    """``n + 1`` log-spaced edges: low bands are narrow, high bands wide, like hearing."""
    return np.geomspace(lo, hi, n + 1)


def band_levels(samples: np.ndarray, sample_rate: int, n: int = N_BANDS) -> np.ndarray:
    """Raw (un-normalised) mean spectral magnitude per band for one audio chunk."""
    x = np.asarray(samples, dtype=np.float64).ravel()
    if x.size < 8:
        return np.zeros(n)
    n_fft = max(1024, 1 << int(np.ceil(np.log2(x.size))))
    mags = np.abs(np.fft.rfft(x * np.hanning(x.size), n=n_fft)) / x.size
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sample_rate)
    edges = band_edges(n)
    out = np.zeros(n)
    for i in range(n):
        sel = (freqs >= edges[i]) & (freqs < edges[i + 1])
        if sel.any():
            out[i] = mags[sel].mean()
    return out


class BandNormalizer:
    """Scales band levels to 0..1 against a slowly decaying per-band peak.

    Makes the display independent of the system volume and of how much energy
    a given voice has in each band.
    """

    def __init__(self, n: int = N_BANDS, decay: float = 0.995, floor: float = 1e-4):
        self.peak = np.full(n, floor)
        self.decay = decay
        self.floor = floor

    def __call__(self, levels: np.ndarray) -> np.ndarray:
        self.peak = np.maximum(np.maximum(self.peak * self.decay, levels), self.floor)
        return np.clip(levels / self.peak, 0.0, 1.0) ** 0.7
