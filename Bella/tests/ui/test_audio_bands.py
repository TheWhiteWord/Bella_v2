import numpy as np
import pytest

from audio_bands import N_BANDS, BandNormalizer, band_edges, band_levels

SR = 48000


def tone(freq, seconds=0.05, amp=0.3):
    t = np.arange(int(SR * seconds)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_edges_are_log_spaced_and_cover_speech():
    e = band_edges()
    assert len(e) == N_BANDS + 1 and e[0] == pytest.approx(120) and e[-1] == pytest.approx(5500)
    ratios = e[1:] / e[:-1]
    assert np.allclose(ratios, ratios[0])


@pytest.mark.parametrize("freq,band", [(170, 0), (300, 1), (600, 2), (1100, 3), (2000, 4), (4000, 5)])
def test_tone_lands_in_its_band(freq, band):
    assert int(np.argmax(band_levels(tone(freq), SR))) == band


def test_silence_and_tiny_chunks_are_zero():
    assert not band_levels(np.zeros(2048), SR).any()
    assert not band_levels(np.ones(3), SR).any()


def test_normalizer_is_volume_independent_and_bounded():
    quiet, loud = BandNormalizer(), BandNormalizer()
    for _ in range(5):
        q = quiet(band_levels(tone(600, amp=0.02), SR))
        l = loud(band_levels(tone(600, amp=0.9), SR))
    assert q.max() == pytest.approx(1.0) and l.max() == pytest.approx(1.0)   # same display level
    assert int(np.argmax(q)) == int(np.argmax(l)) == 2
    assert q.max() <= 1.0 and q.min() >= 0.0


def test_normalizer_stays_quiet_in_silence():
    n = BandNormalizer()
    out = n(np.zeros(N_BANDS))
    assert not out.any()


def test_peak_decays_so_later_quiet_speech_is_visible_again():
    n = BandNormalizer(decay=0.9)
    n(band_levels(tone(600, amp=0.9), SR))
    for _ in range(60):
        out = n(band_levels(tone(600, amp=0.05), SR))
    assert out[2] > 0.5
