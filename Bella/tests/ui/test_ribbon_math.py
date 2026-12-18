# Preserved from ribbon-work (DORMANT suite): tests for the ribbon math
# preserved in wave_math.py (RibbonFader, body_*, ribbon_*, retract_rate).
# Integration as a selectable theme is deferred.

import numpy as np
import pytest

import wave_math as wm
from wave_math import (LISTENING_RGB, IDLE_RGB, RibbonFader, VisualMode,
                       ribbon_amplitude, ribbon_edges,
                       ribbon_half_thickness, ripple_rings, scale_intensity)


def _ribbon_mode_for_state(state) -> VisualMode:
    """Ribbon-era mode_for_state, preserved for the dormant suite.

    The live mode_for_state (patch 0005) maps THINKING to its own mode;
    the ribbon mapping is preserved as the RIBBON_STATE_TO_MODE dict.
    This helper reproduces the original function's semantics
    (case-insensitive, unknown/non-string -> IDLE) against that dict.
    """
    if not isinstance(state, str):
        return VisualMode.IDLE
    return wm.RIBBON_STATE_TO_MODE.get(state.upper(), VisualMode.IDLE)


class TestStateMapping:
    @pytest.mark.parametrize("state,mode", [
        ("LISTENING", VisualMode.LISTENING), ("THINKING", VisualMode.IDLE),
        ("SPEAKING", VisualMode.SPEAKING), ("WARMUP", VisualMode.IDLE),
        ("listening", VisualMode.LISTENING), ("???", VisualMode.IDLE),
        (None, VisualMode.IDLE), (3, VisualMode.IDLE)])
    def test_mode_for_state(self, state, mode):
        assert _ribbon_mode_for_state(state) is mode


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


class TestBody:
    """The one body (user-settled model): a single element with two rest
    forms — the drop (circle) and the stream (line).  Pipes approach from
    both sides, the drop deforms slightly (necks form), the deformation
    freezes, and the flow drains the drop while the stream extends."""

    S = 0.0035   # stream half-thickness used in these tests

    def test_drop_is_a_circle_at_rest(self):
        u = np.linspace(-1, 1, 51)
        h = wm.body_profile(0.0, u, self.S, wm.DOT_HALF)
        # (h - s) / (DOT_HALF - s) is the unit circle profile
        prof = (h - self.S) / (wm.DOT_HALF - self.S)
        assert np.allclose(prof, np.sqrt(np.clip(1 - u * u, 0, 1)), atol=1e-9)
        assert h[len(u) // 2] == pytest.approx(wm.DOT_HALF)

    def test_deformation_phase_holds_the_drop_full(self):
        """Until the drain starts, the drop keeps its full radius."""
        for e in (0.1, 0.2, wm.BODY_DRAIN_AT):
            assert wm.body_drop_radius(e, self.S) == pytest.approx(wm.DOT_HALF)

    def test_neck_eases_then_freezes(self):
        """The taper eases from the circle to the lens/neck shape over
        the morph span, then stops changing."""
        assert wm.body_neck_exponents(0.0) == (pytest.approx(2.0), pytest.approx(0.5))
        end = wm.BODY_SPAN_END if wm.BODY_SPAN_END > 0 else wm.BODY_DRAIN_AT
        p_mid, q_mid = wm.body_neck_exponents(end / 2)
        assert 2.0 < p_mid < wm.LENS_P
        assert 0.5 < q_mid < wm.LENS_Q
        for e in (end, 0.7, 1.0):
            assert wm.body_neck_exponents(e) == (pytest.approx(wm.LENS_P),
                                                 pytest.approx(wm.LENS_Q))

    def test_bulge_stretches_full_span_early_then_concentrates(self):
        """The GIF effect: early in the morph the bulge spans the whole
        reach (the circle deforms into an oval), later it narrows back
        to the drop radius as the line emerges."""
        s = self.S
        half_w = lambda e: wm.DOT_HALF + (0.43 - wm.DOT_HALF) * e
        r = lambda e: wm.body_drop_radius(e, s)
        if wm.BODY_SPAN_END > 0:
            e_early = wm.BODY_SPAN_END / 2
            b = wm.body_bulge_halfwidth(e_early, r(e_early), half_w(e_early))
            assert b > r(e_early)                     # stretched beyond the drop
            assert b <= half_w(e_early)               # but within the reach
        for e in (0.0, 1.0):
            assert wm.body_bulge_halfwidth(e, r(e), half_w(e)) == \
                pytest.approx(r(e))                   # rest and full line unchanged

    def test_drain_empties_the_drop(self):
        """Past the drain point the drop shrinks monotonically to the
        stream thickness — fully drained at full extension."""
        rs = [wm.body_drop_radius(e, self.S) for e in np.linspace(0, 1, 21)]
        assert all(a >= b for a, b in zip(rs, rs[1:]))          # monotone
        assert rs[7] == pytest.approx(wm.DOT_HALF)              # still full at the threshold (e=0.35)
        assert rs[-1] == pytest.approx(self.S)                   # drained at full extension
        assert wm.body_drop_radius(2.0, self.S) == pytest.approx(self.S)   # clamped
        assert wm.body_drop_radius(-1.0, self.S) == pytest.approx(wm.DOT_HALF)

    def test_stream_and_drop_are_one_outline(self):
        """At the sides the body is exactly the stream thickness; in the
        middle it rises to the drop — one continuous profile."""
        u = np.linspace(-1, 1, 51)
        half_w = wm.DOT_HALF + (0.43 - wm.DOT_HALF) * 0.6
        h = wm.body_profile(0.6, u, self.S, half_w)
        assert h[0] == pytest.approx(self.S)                     # stream at the tips
        assert h[-1] == pytest.approx(self.S)
        assert h[len(u) // 2] > self.S                          # drop in the middle
        assert np.all(h >= self.S - 1e-12)                      # never thinner than the stream

    def test_full_extension_is_pure_stream(self):
        """Drained drop + full reach: the body is a uniform stream."""
        u = np.linspace(-1, 1, 51)
        h = wm.body_profile(1.0, u, self.S, 0.43)
        assert np.allclose(h, self.S)

    def test_retract_keeps_the_drop_drained_while_the_line_is_long(self):
        """Retract profile: no circle re-forming while the line is long."""
        for e in (1.0, 0.8, 0.5, wm.RETRACT_REFORM_AT):
            assert wm.body_drop_radius(e, self.S, retract_w=1.0) == pytest.approx(self.S)

    def test_retract_reforms_the_drop_only_when_the_line_is_close(self):
        """Below RETRACT_REFORM_AT the drop swells back, fully round at
        the point — and the expand profile is untouched."""
        z = wm.RETRACT_REFORM_AT
        rs = [wm.body_drop_radius(e, self.S, retract_w=1.0)
              for e in (z * 0.96, z * 0.72, z * 0.48, z * 0.24, 0.0)]
        assert all(b > a for a, b in zip(rs, rs[1:]))          # swelling
        assert rs[0] > self.S
        assert rs[-1] == pytest.approx(wm.DOT_HALF)
        for e in (0.0, 0.2, wm.BODY_DRAIN_AT, 0.6, 1.0):
            assert wm.body_drop_radius(e, self.S, retract_w=0.0) == \
                pytest.approx(wm.body_drop_radius(e, self.S))

    def test_direction_blend_stays_between_the_two_profiles(self):
        """Mid-morph reversal crossfades: the blend never leaves the
        interval between the expand and retract radii."""
        for e in (0.1, 0.3, 0.5, 0.8):
            r0 = wm.body_drop_radius(e, self.S, retract_w=0.0)
            r1 = wm.body_drop_radius(e, self.S, retract_w=1.0)
            rm = wm.body_drop_radius(e, self.S, retract_w=0.5)
            assert min(r0, r1) - 1e-12 <= rm <= max(r0, r1) + 1e-12


class TestRipples:
    def test_rings_are_valid(self):
        for flow in (0.0, 0.3, 0.5, 1.0):
            for phase in np.linspace(-3, 3, 60):
                for r in ripple_rings(phase, flow):
                    assert 0.0 < r.radius <= 1.0
                    assert 0.0 <= r.alpha <= 1.0
                    assert r.width > 0

    def test_outward_rings_grow_with_phase_inward_rings_shrink(self):
        """Phase advances for idle and recedes for listening (see RibbonFader)."""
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
        f = RibbonFader()
        for mode in (VisualMode.LISTENING, VisualMode.IDLE, VisualMode.SPEAKING):
            for _ in range(20):
                f.update(1 / 30, mode)
                assert f.ribbon + f.inward + f.outward == pytest.approx(1.0)

    def test_starts_as_idle_rings(self):
        f = RibbonFader()
        assert (f.ribbon, f.inward, f.outward) == (0.0, 0.0, 1.0)

    def test_fades_to_target_within_the_fade_time(self):
        f = RibbonFader(fade_seconds=0.4)
        self.run(f, VisualMode.LISTENING, 0.4)
        assert f.inward > 0.93
        self.run(f, VisualMode.IDLE, 0.4)
        assert f.outward > 0.93 and f.inward < 0.07

    def test_fade_is_gradual_not_instant(self):
        f = RibbonFader(fade_seconds=0.4)
        f.update(1 / 30, VisualMode.SPEAKING)
        assert 0.0 < f.ribbon < 0.5

    def test_idle_shows_rings_speaking_shows_the_ribbon(self):
        f = RibbonFader()
        self.run(f, VisualMode.IDLE, 1.0)
        assert f.outward > 0.99 and f.ribbon < 0.01
        self.run(f, VisualMode.SPEAKING, 1.0)
        assert f.ribbon > 0.99

    def test_fixed_hues_ignore_hue_drift(self):
        f = RibbonFader()
        self.run(f, VisualMode.LISTENING, 2.0)
        assert f.colors(0.0)[0] == f.colors(0.6, saturation=0.2)[0]
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.0)[0], LISTENING_RGB))
        self.run(f, VisualMode.IDLE, 2.0)
        assert all(abs(a - b) <= 3 for a, b in zip(f.colors(0.3)[0], IDLE_RGB))

    def test_speaking_hue_drifts(self):
        f = RibbonFader()
        self.run(f, VisualMode.SPEAKING, 2.0)
        assert f.colors(0.0)[0] != f.colors(0.3)[0]

    def test_colour_crossfades_through_intermediate_values(self):
        f = RibbonFader(fade_seconds=0.4)
        start = f.colors(0.0)[0]
        f.update(0.05, VisualMode.LISTENING)
        mid = f.colors(0.0)[0]
        assert mid != start and mid != LISTENING_RGB


class TestMorph:
    """The shape choreography: rings <-> point <-> ribbon, and inward <-> outward."""

    def settle(self, mode, seconds=3.0):
        f = RibbonFader()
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
        assert trace[first_ring][1] == 0.0               # ribbon fully retracted first
        assert all(t[1] == 0.0 for t in trace[first_ring:])   # and stays retracted
        assert any(t[0] <= 0.02 and t[1] <= 0.02 for t in trace)
        assert trace[-1][:2] == (1.0, 0.0)

    def test_ribbon_retract_ends_in_a_visible_ploop(self):
        """Full speed while the line is long, then a constant slow rate
        through the ploop zone so the circle re-form is visible — finite,
        no crawl."""
        f = self.settle(VisualMode.SPEAKING)
        dt = 1 / 60
        steps = []
        prev = f.ribbon_extent
        t = 0.0
        zone_t = 0.0
        while f.ribbon_extent > 0.0 and t < 3.0:
            f.update(dt, VisualMode.IDLE)
            t += dt
            e = f.ribbon_extent
            if e > 0.0:                      # skip the final clamping frame
                steps.append((prev, prev - e))
            if prev <= wm.RETRACT_SLOW_AT:
                zone_t += dt
            prev = e
        base = 1.0 / wm.RETRACT_SECONDS
        full = dt * base
        assert steps
        for e, s in steps:
            if e > wm.RETRACT_SLOW_AT + wm.RETRACT_EASE_BAND:
                assert s == pytest.approx(full)          # full speed while long
            elif e <= wm.RETRACT_SLOW_AT:
                assert s == pytest.approx(dt * wm.RETRACT_PLOOP_RATE,
                                          abs=full * 0.02)   # constant ploop rate
            else:
                assert dt * wm.RETRACT_PLOOP_RATE * 0.99 <= s <= full * 1.01
        # the ploop lasts about zone / rate seconds (boundary frames can
        # skip a little into the zone) — visible, and it ends
        expected = wm.RETRACT_SLOW_AT / wm.RETRACT_PLOOP_RATE
        assert zone_t == pytest.approx(expected, abs=max(3 * dt, 0.3 * expected))
        assert zone_t >= 0.5 * expected          # visible, not a blink

    def test_retract_rate_full_then_constant_ploop(self):
        base = 4.0
        assert wm.retract_rate(1.0, base) == pytest.approx(base)
        top = wm.RETRACT_SLOW_AT + wm.RETRACT_EASE_BAND
        assert wm.retract_rate(top, base) == pytest.approx(base)
        assert wm.retract_rate(wm.RETRACT_SLOW_AT, base) == pytest.approx(wm.RETRACT_PLOOP_RATE)
        assert wm.retract_rate(0.0, base) == pytest.approx(wm.RETRACT_PLOOP_RATE)
        mid = wm.retract_rate(wm.RETRACT_SLOW_AT + wm.RETRACT_EASE_BAND / 2, base)
        assert wm.RETRACT_PLOOP_RATE < mid < base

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
