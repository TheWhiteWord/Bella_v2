import numpy as np
import pytest

import wave_math as wm
from wave_math import (LISTENING_RGB, IDLE_RGB, StateFader, VisualMode,
                       mode_for_state, ribbon_amplitude, ribbon_edges,
                       ribbon_half_thickness, ripple_rings, scale_intensity)


class TestStateMapping:
    @pytest.mark.parametrize("state,mode", [
        ("LISTENING", VisualMode.LISTENING), ("THINKING", VisualMode.IDLE),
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


class TestEnvelopeHistory:
    """The ribbon's sound-memory: intensity changes sweep centre -> tips."""

    def tick(self, env, t_start, t_end, value, dt=1 / 30):
        t = t_start
        while t < t_end:
            env.push(t, value)
            t += dt

    def test_a_spike_is_born_at_the_centre_and_travels_outward(self):
        env = wm.EnvelopeHistory()
        self.tick(env, 0.0, 1.0, 0.0)          # a second of silence
        env.push(1.0, 1.0)                     # sudden loud moment
        prof = env.profile(1.05)
        mid = len(prof) // 2
        assert prof[mid] > 0.9                  # the centre shows it immediately
        assert prof[-1] < 0.05                  # the tips have not heard it yet
        assert np.all(np.diff(prof[mid:]) <= 1e-9)   # intensity falls monotonically outward

    def test_after_the_lag_window_the_ribbon_is_uniform_again(self):
        env = wm.EnvelopeHistory()
        self.tick(env, 0.0, 1.0, 0.0)
        self.tick(env, 1.0, 1.5, 1.0)
        prof = env.profile(1.5)
        assert np.allclose(prof, 1.0, atol=0.01)

    def test_a_falling_edge_travels_outward_too(self):
        env = wm.EnvelopeHistory()
        self.tick(env, 0.0, 1.0, 1.0)
        env.push(1.0, 0.0)                      # sudden silence
        prof = env.profile(1.05)
        mid = len(prof) // 2
        assert prof[mid] < 0.1                  # the centre is quiet already
        assert prof[-1] > 0.9                   # the tips are still loud

    def test_values_are_clamped_and_same_time_overwrites(self):
        env = wm.EnvelopeHistory()
        env.push(0.0, 5.0)
        assert env.profile(0.0)[len(wm._POINT_LAG) // 2] == 1.0
        env.push(0.0, -1.0)
        assert env.profile(0.0)[len(wm._POINT_LAG) // 2] == 0.0
        env.push(0.02, 0.5)
        assert len(env._t) == 2

    def test_history_is_bounded(self):
        env = wm.EnvelopeHistory()
        self.tick(env, 0.0, 10.0, 0.5)          # 10 s at 30 Hz
        assert len(env._t) < 45                 # window is ~1 s of samples

    def test_ribbon_amplitudes_are_per_point(self):
        prof = np.zeros(wm.RIBBON_POINTS + 1)
        prof[0] = 1.0
        amps = wm.ribbon_amplitudes(prof)
        assert amps[0] == pytest.approx(0.316)
        assert np.allclose(amps[1:], 0.006)
        x, up, lo = ribbon_edges(amps, 0.2, 0.02)   # array amplitude drives the edges
        assert x.shape == up.shape == lo.shape


class TestRibbonCentre:
    def test_matches_the_band_centre_line(self):
        x1, c = wm.ribbon_centre(0.3, 0.7)
        x2, up, lo = ribbon_edges(0.3, 0.7, 0.02)
        assert np.allclose(x1, x2)
        assert np.allclose(c, (up + lo) / 2)

    def test_flat_when_silent(self):
        _, c = wm.ribbon_centre(0.0, 1.0)
        assert np.allclose(c, 0.0)

    def test_extent_grows_symmetrically_from_the_centre(self):
        x_half, _ = wm.ribbon_centre(0.3, 0.0, extent=0.5)
        x_full, _ = wm.ribbon_centre(0.3, 0.0, extent=1.0)
        assert (x_half[-1] - x_half[0]) < (x_full[-1] - x_full[0])
        assert (x_half[0] + x_half[-1]) / 2 == pytest.approx(0.5)
        assert (x_full[0] + x_full[-1]) / 2 == pytest.approx(0.5)

    def test_accepts_per_point_amplitudes(self):
        prof = np.linspace(0, 1, wm.RIBBON_POINTS + 1)
        x, c = wm.ribbon_centre(wm.ribbon_amplitudes(prof), 0.3)
        assert x.shape == c.shape == (wm.RIBBON_POINTS + 1,)

    def test_centre_at_reproduces_the_grid_curve(self):
        """ribbon_centre_at evaluates the same curve off its grid: the lens
        rides the line's wave instead of drawing a second one."""
        prof = np.linspace(0, 1, wm.RIBBON_POINTS + 1)
        amp = wm.ribbon_amplitudes(prof)
        for extent in (0.0, 0.35, 1.0):
            x, c = wm.ribbon_centre(amp, 0.7, extent=extent)
            assert np.allclose(c, wm.ribbon_centre_at(amp, 0.7, extent, x),
                               atol=1e-12)

    def test_centre_at_flattens_beyond_the_reach(self):
        half_w = wm.ribbon_half_width(0.5)
        beyond = wm.ribbon_centre_at(0.3, 0.0, 0.5, [0.5 + 2 * half_w])
        assert beyond[0] == pytest.approx(0.0)


class TestCoreLens:
    """The dot->line lens under tension (user-settled force model): the
    line's pull is resisted by the circle's structure — the circle holds
    its volume until the line has pulled past LENS_YIELD_AT, then gives
    in mostly by losing volume, fully consumed at full extension."""

    def test_circle_at_rest(self):
        u = np.linspace(-1, 1, 51)
        assert wm.core_lens_exponents(0.0) == (pytest.approx(2.0), pytest.approx(0.5))
        prof = wm.core_lens_profile(0.0, u)
        assert np.allclose(prof, np.sqrt(np.clip(1 - u * u, 0, 1)))   # ellipse
        assert wm.core_lens_height(0.0) == pytest.approx(wm.DOT_HALF)
        assert wm.core_lens_half_width(0.0) == pytest.approx(wm.DOT_HALF)  # round

    def test_yield_is_zero_until_the_threshold_then_ramps_to_one(self):
        assert wm.core_lens_yield(0.0) == 0.0
        assert wm.core_lens_yield(wm.LENS_YIELD_AT) == 0.0
        assert 0.0 < wm.core_lens_yield(0.75) < 1.0
        assert wm.core_lens_yield(1.0) == 1.0
        assert wm.core_lens_yield(2.0) == 1.0          # clamped
        assert wm.core_lens_yield(-1.0) == 0.0

    def test_the_circle_holds_its_volume_until_the_threshold(self):
        """Before the line has pulled far enough, the circle stays round
        and full size — the structure resists."""
        for e in (0.1, 0.3, wm.LENS_YIELD_AT):
            assert wm.core_lens_height(e) == pytest.approx(wm.DOT_HALF)
            assert wm.core_lens_half_width(e) == pytest.approx(wm.DOT_HALF)

    def test_the_hold_warp_is_capped(self):
        """While holding, the silhouette deforms only slightly at the
        contact points, up to a capped tension."""
        for e in (0.2, 0.4, wm.LENS_YIELD_AT):
            p, q = wm.core_lens_exponents(e)
            k = (p - wm.LENS_P0) / (wm.LENS_P1 - wm.LENS_P0)
            assert 0.0 <= k <= wm.LENS_HOLD_SHAPE + 1e-12

    def test_yield_loses_volume(self):
        """Past the threshold the circle gives in by losing volume:
        height collapses monotonically to the line's own thickness."""
        hs = [wm.core_lens_height(e) for e in np.linspace(0, 1, 21)]
        assert all(a >= b for a, b in zip(hs, hs[1:]))          # monotone
        assert hs[15] < hs[12] < wm.DOT_HALF                   # shrinking past the threshold
        assert wm.core_lens_height(1.0) == pytest.approx(wm.LINE_HALF)

    def test_the_deformed_area_grows_only_slightly(self):
        """Width exceeds height only during yield, and by a capped amount."""
        for e in np.linspace(0, 1, 21):
            extra = wm.core_lens_half_width(e) - wm.core_lens_height(e)
            assert -1e-12 <= extra <= wm.LENS_W_MAX + 1e-12
        assert wm.core_lens_half_width(1.0) == pytest.approx(
            wm.LINE_HALF + wm.LENS_W_MAX)

    def test_exponents_are_monotone_and_reach_their_targets(self):
        ps, qs = [], []
        for e in np.linspace(0, 1, 11):
            p, q = wm.core_lens_exponents(e)
            ps.append(p)
            qs.append(q)
        assert all(a <= b + 1e-12 for a, b in zip(ps, ps[1:]))
        assert all(a <= b + 1e-12 for a, b in zip(qs, qs[1:]))
        assert ps[-1] == pytest.approx(wm.LENS_P1)
        assert qs[-1] == pytest.approx(wm.LENS_Q1)
        assert wm.core_lens_exponents(-1.0) == wm.core_lens_exponents(0.0)
        assert wm.core_lens_exponents(2.0) == wm.core_lens_exponents(1.0)

    def test_tips_become_pointed(self):
        u = np.linspace(-1, 1, 51)
        # q >= 1 gives a finite/zero slope at the tips (pointed), q < 1 a
        # vertical tangent (blunt); q crosses 1 during the yield
        _, q_mid = wm.core_lens_exponents(0.75)
        _, q_end = wm.core_lens_exponents(1.0)
        assert q_mid < 1.0 < q_end
        mid = wm.core_lens_profile(0.75, u)
        end = wm.core_lens_profile(1.0, u)
        assert mid[0] == pytest.approx(0.0) and end[0] == pytest.approx(0.0)
        assert end[3] < mid[3]      # the late profile hugs the axis (needle)

    def test_central_mass_stays_rounded(self):
        """p >= 2 keeps a zero slope at the centre: the bulge never
        develops a cusp, it stays rounded while the ends taper."""
        u = np.linspace(-1, 1, 51)
        for e in (0.0, 0.5, 1.0):
            prof = wm.core_lens_profile(e, u)
            mid = len(u) // 2
            assert prof[mid] == pytest.approx(1.0)               # full height at centre
            assert prof[mid - 1] > prof[mid - 2] > prof[mid - 3]  # smooth rounded top

    def test_clamped(self):
        assert wm.core_lens_height(-1.0) == pytest.approx(wm.DOT_HALF)
        assert wm.core_lens_height(2.0) == pytest.approx(wm.LINE_HALF)
        u = np.array([-2.0, 0.0, 2.0])
        assert np.all(wm.core_lens_profile(0.7, u) >= 0.0)


class TestRipples:
    def test_rings_are_valid(self):
        for flow in (0.0, 0.3, 0.5, 1.0):
            for phase in np.linspace(-3, 3, 60):
                for r in ripple_rings(phase, flow):
                    assert 0.0 < r.radius <= 1.0
                    assert 0.0 <= r.alpha <= 1.0
                    assert r.width > 0

    def test_outward_rings_grow_with_phase_inward_rings_shrink(self):
        """Phase advances for idle and recedes for listening (see StateFader)."""
        def moved(flow, d_phase):
            a = [r.radius for r in ripple_rings(0.20, flow)]
            b = [r.radius for r in ripple_rings(0.20 + d_phase, flow)]
            deltas = [y - x for x, y in zip(a, b)]       # same ring, before vs after
            return [m for m in deltas if abs(m) < 0.3]   # ignore the ring that wrapped
        assert all(m > 0 for m in moved(1.0, +0.03))     # idle: expands
        assert all(m < 0 for m in moved(0.0, -0.03))     # listening: contracts

    def test_wrap_around_is_invisible_at_every_flow(self):
        for flow in (0.0, 0.4, 1.0):
            near_zero = ripple_rings(0.0, flow, count=1)[0]       # u == 0
            near_one = ripple_rings(0.999999, flow, count=1)[0]   # u -> 1
            assert near_zero.alpha < 0.01 and near_one.alpha < 0.01

    def test_ring_shape_is_continuous_in_flow(self):
        """Blending inward -> outward must not jump (that is the smooth reversal)."""
        prev = ripple_rings(0.37, 0.0)
        for flow in np.linspace(0.02, 1.0, 50):
            cur = ripple_rings(0.37, flow)
            for a, b in zip(prev, cur):
                assert abs(a.radius - b.radius) < 0.05
                assert abs(a.alpha - b.alpha) < 0.05
            prev = cur

    def test_phase_is_periodic(self):
        a = ripple_rings(0.3, 0.7)
        b = ripple_rings(1.3, 0.7)
        assert [round(r.radius, 6) for r in a] == [round(r.radius, 6) for r in b]

    def test_rings_are_staggered(self):
        radii = [r.radius for r in ripple_rings(0.4, 1.0, count=5)]
        assert len(set(round(x, 3) for x in radii)) == 5


class TestRibbonExtent:
    def test_zero_extent_is_a_round_point(self):
        x, up, lo = ribbon_edges(0.0, 0.0, wm.ribbon_half_thickness(0.0), extent=0.0)
        half_w = (x[-1] - x[0]) / 2
        half_h = (lo[len(lo) // 2] - up[len(up) // 2]) / 2
        assert half_w == pytest.approx(wm.DOT_HALF)
        assert half_h == pytest.approx(0.024, abs=0.002)      # ~ a circle, same size as the core dot
        assert (x[0] + x[-1]) / 2 == pytest.approx(0.5)

    def test_full_extent_matches_the_original_ribbon(self):
        x, up, lo = ribbon_edges(0.3, 0.5, 0.024)
        assert x[0] == pytest.approx(0.07) and x[-1] == pytest.approx(0.93)

    def test_extent_grows_monotonically_and_stays_centred(self):
        widths = []
        for e in np.linspace(0, 1, 11):
            x, _, _ = ribbon_edges(0.0, 0.0, 0.02, extent=e)
            widths.append(x[-1] - x[0])
            assert (x[0] + x[-1]) / 2 == pytest.approx(0.5)
        assert all(b > a for a, b in zip(widths, widths[1:]))


class TestFader:
    def run(self, fader, mode, seconds, dt=1 / 30):
        for _ in range(int(seconds / dt)):
            fader.update(dt, mode)

    def test_weights_always_sum_to_one(self):
        f = StateFader()
        for mode in (VisualMode.LISTENING, VisualMode.IDLE, VisualMode.SPEAKING):
            for _ in range(20):
                f.update(1 / 30, mode)
                assert f.ribbon + f.inward + f.outward == pytest.approx(1.0)

    def test_starts_as_idle_rings(self):
        f = StateFader()
        assert (f.ribbon, f.inward, f.outward) == (0.0, 0.0, 1.0)

    def test_fades_to_target_within_the_fade_time(self):
        f = StateFader(fade_seconds=0.4)
        self.run(f, VisualMode.LISTENING, 0.4)
        assert f.inward > 0.93
        self.run(f, VisualMode.IDLE, 0.4)
        assert f.outward > 0.93 and f.inward < 0.07

    def test_fade_is_gradual_not_instant(self):
        f = StateFader(fade_seconds=0.4)
        f.update(1 / 30, VisualMode.SPEAKING)
        assert 0.0 < f.ribbon < 0.5

    def test_idle_shows_rings_speaking_shows_the_ribbon(self):
        f = StateFader()
        self.run(f, VisualMode.IDLE, 1.0)
        assert f.outward > 0.99 and f.ribbon < 0.01
        self.run(f, VisualMode.SPEAKING, 1.0)
        assert f.ribbon > 0.99

    def test_fixed_hues_ignore_hue_drift(self):
        f = StateFader()
        self.run(f, VisualMode.LISTENING, 2.0)
        assert f.colors(0.0)[0] == f.colors(0.6, saturation=0.2)[0]
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.0)[0], LISTENING_RGB))
        self.run(f, VisualMode.IDLE, 2.0)
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.3)[0], IDLE_RGB))

    def test_speaking_hue_drifts(self):
        f = StateFader()
        self.run(f, VisualMode.SPEAKING, 2.0)
        assert f.colors(0.0)[0] != f.colors(0.3)[0]

    def test_colour_crossfades_through_intermediate_values(self):
        f = StateFader(fade_seconds=0.4)
        start = f.colors(0.0)[0]
        f.update(0.05, VisualMode.LISTENING)
        mid = f.colors(0.0)[0]
        assert mid != start and mid != LISTENING_RGB


class TestMorph:
    """The shape choreography: rings <-> point <-> ribbon, and inward <-> outward."""

    def settle(self, mode, seconds=3.0):
        f = StateFader()
        for _ in range(int(seconds * 60)):
            f.update(1 / 60, mode)
        return f

    def run(self, f, mode, seconds, dt=1 / 60):
        trace = []
        for _ in range(int(round(seconds / dt))):
            f.update(dt, mode)
            trace.append((f.ring_scale, f.ribbon_extent, f.flow, f.phase))
        return trace

    def test_resting_shapes(self):
        f = self.settle(VisualMode.SPEAKING)
        assert (f.ring_scale, f.ribbon_extent) == (0.0, 1.0)
        f = self.settle(VisualMode.LISTENING)
        assert (f.ring_scale, f.ribbon_extent, f.flow) == (1.0, 0.0, 0.0)
        f = self.settle(VisualMode.IDLE)
        assert (f.ring_scale, f.ribbon_extent, f.flow) == (1.0, 0.0, 1.0)

    def test_rings_to_ribbon_goes_through_the_point(self):
        f = self.settle(VisualMode.LISTENING)
        trace = self.run(f, VisualMode.SPEAKING, 1.0)
        # rings gather completely BEFORE the ribbon starts to grow
        first_ribbon = next(i for i, t in enumerate(trace) if t[1] > 0.0)
        assert trace[first_ribbon - 1][0] <= 0.02
        assert all(t[0] >= trace[first_ribbon][0] for t in trace[:first_ribbon])
        # there is a moment with neither rings nor ribbon: just the point
        assert any(t[0] <= 0.02 and t[1] <= 0.02 for t in trace)
        # the whole morph takes about GATHER + EXPAND
        done = next(i for i, t in enumerate(trace) if t[1] >= 0.999) / 60
        assert wm.GATHER_SECONDS < done < wm.GATHER_SECONDS + wm.EXPAND_SECONDS + 0.1

    def test_ribbon_to_rings_goes_through_the_point(self):
        f = self.settle(VisualMode.SPEAKING)
        trace = self.run(f, VisualMode.IDLE, 1.0)
        first_ring = next(i for i, t in enumerate(trace) if t[0] > 0.0)
        assert trace[first_ring - 1][1] <= 0.02          # ribbon fully retracted first
        assert any(t[0] <= 0.02 and t[1] <= 0.02 for t in trace)
        assert trace[-1][:2] == (1.0, 0.0)

    def test_never_rings_and_ribbon_at_full_size_together(self):
        for start, end in ((VisualMode.LISTENING, VisualMode.SPEAKING),
                           (VisualMode.SPEAKING, VisualMode.IDLE)):
            f = self.settle(start)
            for ring, rib, *_ in self.run(f, end, 1.2):
                assert ring <= 0.05 or rib <= 0.05

    def test_shape_changes_are_continuous_frame_to_frame(self):
        f = self.settle(VisualMode.LISTENING)
        prev = None
        modes = [(VisualMode.SPEAKING, 1.0), (VisualMode.IDLE, 1.0),
                 (VisualMode.LISTENING, 1.0), (VisualMode.IDLE, 0.5)]
        for mode, secs in modes:
            for t in self.run(f, mode, secs):
                if prev:
                    assert abs(t[0] - prev[0]) < 0.1 and abs(t[1] - prev[1]) < 0.1   # smoothstep peaks at ~0.083/frame
                    if t[0] > 0.02 and prev[0] > 0.02:      # flow may snap only while rings are hidden
                        assert abs(t[2] - prev[2]) < 0.06
                prev = t

    def test_interrupting_a_morph_reverses_it_without_a_jump(self):
        f = self.settle(VisualMode.LISTENING)
        self.run(f, VisualMode.SPEAKING, 0.15)           # rings half gathered
        mid = f.ring_scale
        assert 0.1 < mid < 0.9
        self.run(f, VisualMode.LISTENING, 1 / 60)
        assert abs(f.ring_scale - mid) < 0.1
        self.run(f, VisualMode.LISTENING, 1.0)
        assert f.ring_scale == 1.0 and f.ribbon_extent == 0.0

    def test_listening_to_idle_keeps_rings_and_reverses_smoothly(self):
        f = self.settle(VisualMode.LISTENING)
        trace = self.run(f, VisualMode.IDLE, 1.2)
        assert all(t[0] == 1.0 and t[1] == 0.0 for t in trace)     # rings never collapse
        flows = [t[2] for t in trace]
        assert all(b >= a for a, b in zip(flows, flows[1:])) and flows[-1] == 1.0
        phases = [t[3] for t in trace]
        velocity = [b - a for a, b in zip(phases, phases[1:])]
        assert velocity[0] < 0 < velocity[-1]            # inward at first, outward at the end
        assert min(abs(v) for v in velocity) < 0.1 * abs(velocity[0])   # passes through a hover
        # no instantaneous reversal: velocity changes sign smoothly
        assert max(abs(b - a) for a, b in zip(velocity, velocity[1:])) < 0.2 * abs(velocity[0])

    def test_hidden_rings_snap_to_the_new_direction(self):
        """Speaking -> idle must not play an inward-to-outward reversal."""
        f = self.settle(VisualMode.LISTENING)
        self.run(f, VisualMode.SPEAKING, 1.0)
        trace = self.run(f, VisualMode.IDLE, 1.0)
        emerged = [t for t in trace if t[0] > 0.05]
        assert emerged and all(t[2] == 1.0 for t in emerged)

    def test_phase_moves_inward_for_listening_outward_for_idle(self):
        f = self.settle(VisualMode.LISTENING)
        p0 = f.phase
        self.run(f, VisualMode.LISTENING, 0.5)
        assert f.phase < p0
        f = self.settle(VisualMode.IDLE)
        p0 = f.phase
        self.run(f, VisualMode.IDLE, 0.5)
        assert f.phase > p0
