import numpy as np
import pytest

import wave_math as wm
from wave_math import (LISTENING_RGB, THINKING_RGB, StateFader, VisualMode,
                       mode_for_state, ribbon_amplitude, ribbon_edges,
                       ribbon_half_thickness, ripple_rings, scale_intensity)


class TestStateMapping:
    @pytest.mark.parametrize("state,mode", [
        ("LISTENING", VisualMode.LISTENING), ("THINKING", VisualMode.THINKING),
        ("SPEAKING", VisualMode.SPEAKING), ("WARMUP", VisualMode.IDLE),
        ("listening", VisualMode.LISTENING), ("???", VisualMode.IDLE),
        (None, VisualMode.IDLE), (3, VisualMode.IDLE)])
    def test_mode_for_state(self, state, mode):
        assert mode_for_state(state) is mode


class TestIntensity:
    def test_clamped_to_unit_interval(self):
        assert scale_intensity(-1) == 0.0
        assert scale_intensity(5) == 1.0

    def test_sensitivity_curve_boosts_quiet_audio(self):
        assert scale_intensity(0.25, 2.0) == pytest.approx(0.5)
        assert scale_intensity(0.25, 1.0) == pytest.approx(0.25)

    def test_zero_sensitivity_does_not_blow_up(self):
        assert 0.0 <= scale_intensity(0.5, 0.0) <= 1.0


class TestRibbon:
    def test_flat_when_silent_and_symmetric_thickness(self):
        x, up, lo = ribbon_edges(0.0, 0.0, 0.02)
        assert np.allclose((up + lo) / 2, 0.0)           # centre line flat
        assert np.all(lo >= up)

    def test_tips_taper_and_stay_inside(self):
        x, up, lo = ribbon_edges(0.3, 1.0, 0.024)
        assert lo[0] - up[0] < 0.01 and lo[-1] - up[-1] < 0.01   # pointed ends
        assert lo[len(lo) // 2] - up[len(up) // 2] > 0.04        # fat middle
        assert x[0] > 0.0 and x[-1] < 1.0

    def test_amplitude_bounds_centre_line(self):
        amp = ribbon_amplitude(1.0)
        x, up, lo = ribbon_edges(amp, 0.3, ribbon_half_thickness(1.0))
        assert np.max(np.abs((up + lo) / 2)) <= amp + 1e-9
        assert amp < 0.5   # never taller than the bubble radius

    def test_louder_means_taller_and_thinner(self):
        assert ribbon_amplitude(0.9) > ribbon_amplitude(0.1) > 0
        assert ribbon_half_thickness(0.9) < ribbon_half_thickness(0.1)

    def test_phase_moves_the_wave(self):
        _, up1, _ = ribbon_edges(0.2, 0.0, 0.02)
        _, up2, _ = ribbon_edges(0.2, 1.0, 0.02)
        assert not np.allclose(up1, up2)

    def test_point_count_is_constant(self):
        x, up, lo = ribbon_edges(0.2, 0.0, 0.02)
        assert len(x) == len(up) == len(lo) == wm.RIBBON_POINTS + 1


class TestRipples:
    def test_rings_are_valid(self):
        for outward in (True, False):
            for t in np.linspace(0, 5, 40):
                for r in ripple_rings(t, outward):
                    assert 0.0 < r.radius <= 1.0
                    assert 0.0 <= r.alpha <= 1.0
                    assert r.width > 0

    def test_thinking_expands_listening_contracts(self):
        for outward in (True, False):
            before = sorted(r.radius for r in ripple_rings(0.20, outward))
            after = sorted(r.radius for r in ripple_rings(0.25, outward))
            moved = [b - a for a, b in zip(before, after)]
            ok = [m for m in moved if abs(m) <= 0.3]   # ignore the ring that wrapped
            assert len(ok) >= len(moved) - 1 and ok
            assert all(m > 0 for m in ok) if outward else all(m < 0 for m in ok)

    def test_period_repeats(self):
        a = ripple_rings(0.3, True, period=1.6)
        b = ripple_rings(0.3 + 1.6, True, period=1.6)
        assert [round(r.radius, 6) for r in a] == [round(r.radius, 6) for r in b]

    def test_rings_are_staggered(self):
        radii = [r.radius for r in ripple_rings(0.4, True, count=5)]
        assert len(set(round(x, 3) for x in radii)) == 5


class TestFader:
    def run(self, fader, mode, seconds, dt=1 / 30):
        for _ in range(int(seconds / dt)):
            fader.update(dt, mode)

    def test_weights_always_sum_to_one(self):
        f = StateFader()
        for mode in (VisualMode.LISTENING, VisualMode.THINKING, VisualMode.SPEAKING):
            for _ in range(20):
                f.update(1 / 30, mode)
                assert f.ribbon + f.inward + f.outward == pytest.approx(1.0)

    def test_starts_as_ribbon(self):
        f = StateFader()
        assert (f.ribbon, f.inward, f.outward) == (1.0, 0.0, 0.0)

    def test_fades_to_target_within_the_fade_time(self):
        f = StateFader(fade_seconds=0.4)
        self.run(f, VisualMode.LISTENING, 0.4)
        assert f.inward > 0.93
        self.run(f, VisualMode.THINKING, 0.4)
        assert f.outward > 0.93 and f.inward < 0.07

    def test_fade_is_gradual_not_instant(self):
        f = StateFader(fade_seconds=0.4)
        f.update(1 / 30, VisualMode.THINKING)
        assert 0.0 < f.outward < 0.5

    def test_idle_and_speaking_both_show_the_ribbon(self):
        f = StateFader()
        self.run(f, VisualMode.THINKING, 1.0)
        self.run(f, VisualMode.IDLE, 1.0)
        assert f.ribbon > 0.99

    def test_fixed_hues_ignore_hue_drift(self):
        f = StateFader()
        self.run(f, VisualMode.LISTENING, 2.0)
        assert f.colors(0.0)[0] == f.colors(0.6, saturation=0.2)[0]
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.0)[0], LISTENING_RGB))
        self.run(f, VisualMode.THINKING, 2.0)
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.3)[0], THINKING_RGB))

    def test_speaking_hue_drifts(self):
        f = StateFader()
        assert f.colors(0.0)[0] != f.colors(0.3)[0]

    def test_colour_crossfades_through_intermediate_values(self):
        f = StateFader(fade_seconds=0.4)
        start = f.colors(0.0)[0]
        f.update(0.05, VisualMode.LISTENING)
        mid = f.colors(0.0)[0]
        assert mid != start and mid != LISTENING_RGB
