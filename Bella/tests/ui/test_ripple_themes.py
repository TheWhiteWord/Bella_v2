import math

import numpy as np
import pytest

from audio_bands import N_BANDS
from ripple_themes import (DEFAULT_THEME, THEMES, Curve, Dot, Glow, Ring, VoiceState,
                           ambient_rings, get_theme)


def speaking_voice(level_fn, seconds, bands_fn=None, dt=1 / 60):
    v = VoiceState()
    t = 0.0
    while t < seconds:
        v.update(dt, level_fn(t), bands_fn(t) if bands_fn else None)
        t += dt
    return v


def one_syllable(peak):
    """Silence, one syllable of height `peak`, then settle."""
    return speaking_voice(lambda t: peak * math.exp(-6 * (t - 0.3)) if t > 0.3 else 0.0, 0.7)


def check_valid(shapes):
    for s in shapes:
        assert 0.0 <= s.alpha <= 1.0 and 0.0 <= s.speak <= 1.0
        if isinstance(s, Ring):
            assert 0.0 < s.radius <= 1.0 and s.width > 0
        elif isinstance(s, Dot):
            assert math.hypot(s.x, s.y) <= 1.0 and s.radius > 0
        elif isinstance(s, Glow):
            assert 0.0 < s.radius <= 1.0
        elif isinstance(s, Curve):
            assert s.points.shape[1] == 2 and np.isfinite(s.points).all()
            assert np.abs(s.points).max() <= 1.0 and s.width > 0


class TestRegistry:
    def test_five_themes_with_stone_drops_as_default(self):
        assert list(THEMES) == ["stone_drops", "radial_timeline", "dot_field",
                                "spectrum_pond", "ribbon"]
        assert DEFAULT_THEME == "stone_drops" == next(iter(THEMES))

    def test_every_theme_is_described(self):
        for key, theme in THEMES.items():
            assert theme.key == key and theme.label and len(theme.description) > 30

    def test_unknown_key_falls_back_to_default(self):
        assert get_theme("nope").key == DEFAULT_THEME
        assert get_theme(None).key == DEFAULT_THEME


class TestAmbientRings:
    def test_rings_are_valid_at_every_flow(self):
        for flow in (0.0, 0.3, 0.5, 1.0):
            for phase in np.linspace(-3, 3, 60):
                for r in ambient_rings(phase, flow):
                    assert 0.0 < r.radius <= 1.0 and 0.0 <= r.alpha <= 1.0 and r.width > 0

    def test_outward_rings_grow_with_phase_inward_rings_shrink(self):
        def moved(flow, d_phase):
            a = [r.radius for r in ambient_rings(0.20, flow)]
            b = [r.radius for r in ambient_rings(0.20 + d_phase, flow)]
            return [y - x for x, y in zip(a, b) if abs(y - x) < 0.3]   # skip the wrapped ring
        assert all(m > 0 for m in moved(1.0, +0.03))
        assert all(m < 0 for m in moved(0.0, -0.03))

    def test_wrap_around_is_invisible_at_every_flow(self):
        for flow in (0.0, 0.4, 1.0):
            assert ambient_rings(0.0, flow, count=1)[0].alpha < 0.01
            assert ambient_rings(0.999999, flow, count=1)[0].alpha < 0.01

    def test_shape_is_continuous_in_flow(self):
        prev = ambient_rings(0.37, 0.0)
        for flow in np.linspace(0.02, 1.0, 50):
            cur = ambient_rings(0.37, flow)
            for a, b in zip(prev, cur):
                assert abs(a.radius - b.radius) < 0.05 and abs(a.alpha - b.alpha) < 0.05
            prev = cur


class TestVoiceState:
    def test_silence_has_no_onsets(self):
        v = speaking_voice(lambda t: 0.0, 2.0)
        assert v.onsets == []

    def test_a_syllable_is_one_onset_with_its_peak_as_amplitude(self):
        v = one_syllable(0.8)
        assert len(v.onsets) == 1
        assert v.onsets[0][1] == pytest.approx(0.8, abs=0.1)

    def test_two_syllables_are_two_onsets(self):
        def level(t):
            return 0.7 * math.exp(-8 * (t % 0.4)) if t > 0.1 else 0.0
        v = speaking_voice(level, 1.3)
        assert len(v.onsets) >= 3

    def test_a_sustained_tone_is_one_onset_not_a_machine_gun(self):
        v = speaking_voice(lambda t: 0.6 if t > 0.2 else 0.0, 3.0)
        assert len(v.onsets) == 1

    def test_quiet_noise_is_ignored(self):
        v = speaking_voice(lambda t: 0.05 + 0.04 * math.sin(t * 40), 2.0)
        assert v.onsets == []

    def test_refractory_period_blocks_jitter(self):
        def level(t):
            return 0.7 if (int(t * 200) % 4 < 2 and t > 0.2) else 0.2   # 50 Hz flicker
        v = speaking_voice(level, 1.0)
        gaps = np.diff([o[0] for o in v.onsets])
        assert len(v.onsets) >= 1 and (gaps >= VoiceState.ONSET_GAP - 1e-9).all()

    def test_old_onsets_and_emissions_are_pruned(self):
        v = speaking_voice(lambda t: 0.8 if t < 0.5 else 0.0, 8.0)
        assert v.onsets == [] and all(v.t - te < 2.0 for te, _ in v.emissions)

    def test_emissions_are_steady(self):
        v = speaking_voice(lambda t: 0.5, 1.0)
        times = [te for te, _ in v.emissions]
        gaps = np.diff(times)
        assert len(times) >= 5 and np.allclose(gaps, VoiceState.EMIT_PERIOD, atol=0.02)

    def test_bands_follow_the_level_when_none_are_given(self):
        v = speaking_voice(lambda t: 0.6, 1.0)
        assert all(b == pytest.approx(0.6, abs=0.02) for b in v.bands)

    def test_given_bands_are_smoothed_clamped_and_sized(self):
        v = VoiceState()
        v.update(1 / 60, 0.5, [5.0, -1.0, 0.5, 0.5, 0.5, 0.5])
        assert len(v.bands) == N_BANDS and all(0.0 <= b <= 1.0 for b in v.bands)
        assert 0.0 < v.bands[0] < 1.0               # eased, not snapped
        v.update(1 / 60, 0.5, [0.1])                  # wrong length: ignored, falls back to level
        assert len(v.bands) == N_BANDS


@pytest.mark.parametrize("key", list(THEMES))
class TestEveryTheme:
    def frame(self, key, voice, phase=0.3, flow=0.5, w_amb=0.5, w_spk=0.5):
        return get_theme(key).primitives(phase, flow, w_amb, voice, w_spk)

    def test_shapes_are_valid_in_every_state_mix(self, key):
        voice = speaking_voice(lambda t: 0.7 * abs(math.sin(t * 7)), 2.0,
                               lambda t: [abs(math.sin(t * (2 + i))) for i in range(N_BANDS)])
        for w_amb, w_spk in ((1, 0), (0, 1), (0.5, 0.5), (0.2, 0.8)):
            for flow in (0.0, 0.5, 1.0):
                for phase in (0.0, 0.37, -1.2):
                    check_valid(self.frame(key, voice, phase, flow, w_amb, w_spk))

    def test_layers_below_threshold_draw_nothing(self, key):
        assert self.frame(key, VoiceState(), w_amb=0.0, w_spk=0.0) == []

    def test_ambient_layer_uses_the_ambient_colour(self, key):
        shapes = self.frame(key, VoiceState(), w_amb=1.0, w_spk=0.0)
        assert shapes and all(s.speak == 0.0 for s in shapes)

    def test_speaking_layer_uses_the_speaking_colour(self, key):
        if key == "ribbon":
            # the ribbon's speaking look is the widget-painted one-body
            # morph, not primitives — its speaking layer is empty by design
            assert get_theme(key).speaking(one_syllable(0.8), 1.0) == []
            return
        voice = one_syllable(0.8)
        shapes = get_theme(key).primitives(0.0, 0.0, 0.0, voice, 1.0)
        assert shapes and all(s.speak == 1.0 for s in shapes)

    def test_deterministic(self, key):
        voice = one_syllable(0.8)
        a = self.frame(key, voice)
        b = self.frame(key, voice)
        assert len(a) == len(b)
        assert all(type(x) is type(y) for x, y in zip(a, b))

    def test_stays_calm_in_silence(self, key):
        shapes = get_theme(key).primitives(0.0, 0.0, 0.0, VoiceState(), 1.0)
        # silent speaking layer: nothing travelling (A, B, C) or quiet still rings (D)
        bright = [s for s in shapes if s.alpha > 0.75]
        assert not bright


class TestLoudnessIsVisible:
    def speak(self, key, peak, bands=None):
        voice = speaking_voice(lambda t: peak * math.exp(-6 * (t - 0.3)) if t > 0.3 else 0.0, 0.5,
                               (lambda t: bands) if bands else None)
        return get_theme(key).primitives(0.0, 0.0, 0.0, voice, 1.0)

    def test_stone_drops_loud_splashes_are_bigger_and_brighter(self):
        soft, loud = self.speak("stone_drops", 0.35), self.speak("stone_drops", 0.95)
        rings = lambda s: [x for x in s if isinstance(x, Ring)]
        assert len(rings(loud)) > len(rings(soft))
        assert max(r.width for r in rings(loud)) > 1.5 * max(r.width for r in rings(soft))
        assert max(r.alpha for r in rings(loud)) > max(r.alpha for r in rings(soft))
        assert any(isinstance(x, Glow) for x in loud)

    def test_radial_timeline_loud_rings_are_thicker_and_silence_nearly_vanishes(self):
        soft, loud = self.speak("radial_timeline", 0.3), self.speak("radial_timeline", 1.0)
        assert max(r.width for r in loud) > 2 * max(r.width for r in soft)
        quiet = get_theme("radial_timeline").primitives(0.0, 0.0, 0.0, speaking_voice(lambda t: 0.0, 1.0), 1.0)
        assert all(r.alpha < 0.06 for r in quiet)

    def test_dot_field_crest_swells_the_dots(self):
        silent = get_theme("dot_field").primitives(0.0, 0.0, 0.0, speaking_voice(lambda t: 0.0, 0.5), 1.0)
        loud = self.speak("dot_field", 1.0)
        assert max(d.radius for d in loud) > 1.5 * max(d.radius for d in silent)
        assert len(loud) == len(silent)             # same lattice, only sizes/brightness change

    def test_spectrum_pond_bands_deform_their_own_ring(self):
        def deviation(shapes, i):
            c = shapes[i]
            r = np.hypot(c.points[:, 0], c.points[:, 1])
            return r.max() - r.min()
        flat = self.speak("spectrum_pond", 0.8, bands=[0.0] * N_BANDS)
        raised = self.speak("spectrum_pond", 0.8, bands=[0, 0, 0, 0, 0, 1.0])
        assert deviation(flat, 5) < 0.005
        assert deviation(raised, 5) > 0.05
        assert deviation(raised, 0) < 0.01          # other bands stay calm


def test_dot_field_lattice_is_stable():
    voice = VoiceState()
    a = get_theme("dot_field").primitives(0.1, 0.0, 1.0, voice, 0.0)
    b = get_theme("dot_field").primitives(0.9, 1.0, 1.0, voice, 0.0)
    assert [(d.x, d.y) for d in a] == [(d.x, d.y) for d in b]
    assert len({(round(d.x, 6), round(d.y, 6)) for d in a}) == len(a)
