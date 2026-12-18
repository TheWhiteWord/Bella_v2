import pytest

import wave_math as wm
from wave_math import (LISTENING_RGB, THINKING_RGB, StateFader, VisualMode, ease_out,
                       mode_for_state, scale_intensity, smoothstep)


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


def test_easing_helpers():
    assert smoothstep(-1) == 0.0 and smoothstep(2) == 1.0 and smoothstep(0.5) == 0.5
    assert ease_out(0) == 0.0 and ease_out(1) == 1.0
    assert ease_out(0.5) > 0.5          # fast start, slow finish


class TestFader:
    def run(self, fader, mode, seconds, dt=1 / 60):
        trace = []
        for _ in range(int(round(seconds / dt))):
            fader.update(dt, mode)
            trace.append((fader.flow, fader.phase, fader.ambient, fader.speaking))
        return trace

    def settle(self, mode, seconds=3.0):
        f = StateFader()
        self.run(f, mode, seconds)
        return f

    def test_weights_always_sum_to_one(self):
        f = StateFader()
        for mode in (VisualMode.LISTENING, VisualMode.THINKING, VisualMode.SPEAKING):
            for _ in range(20):
                f.update(1 / 30, mode)
                assert f.speaking + f.listening + f.thinking == pytest.approx(1.0)

    def test_starts_calm_as_the_speaking_layer(self):
        f = StateFader()
        assert (f.speaking, f.ambient) == (1.0, 0.0)

    def test_fades_to_target_within_the_fade_time(self):
        f = StateFader(fade_seconds=0.4)
        self.run(f, VisualMode.LISTENING, 0.4)
        assert f.listening > 0.93
        self.run(f, VisualMode.THINKING, 0.4)
        assert f.thinking > 0.93 and f.listening < 0.07

    def test_fade_is_gradual_not_instant(self):
        f = StateFader(fade_seconds=0.4)
        f.update(1 / 30, VisualMode.THINKING)
        assert 0.0 < f.thinking < 0.5

    def test_idle_and_speaking_share_the_speaking_layer(self):
        f = self.settle(VisualMode.THINKING)
        self.run(f, VisualMode.IDLE, 1.5)
        assert f.speaking > 0.98

    def test_flow_is_inward_for_listening_outward_for_thinking(self):
        assert self.settle(VisualMode.LISTENING).flow == pytest.approx(0.0, abs=1e-6)
        assert self.settle(VisualMode.THINKING).flow == pytest.approx(1.0, abs=1e-6)

    def test_phase_moves_inward_for_listening_outward_for_thinking(self):
        f = self.settle(VisualMode.LISTENING)
        p0 = f.phase
        self.run(f, VisualMode.LISTENING, 0.5)
        assert f.phase < p0
        f = self.settle(VisualMode.THINKING)
        p0 = f.phase
        self.run(f, VisualMode.THINKING, 0.5)
        assert f.phase > p0

    def test_listening_to_thinking_reverses_smoothly_through_a_hover(self):
        f = self.settle(VisualMode.LISTENING)
        trace = self.run(f, VisualMode.THINKING, 1.5)
        flows = [t[0] for t in trace]
        assert all(b >= a for a, b in zip(flows, flows[1:])) and flows[-1] > 0.99
        assert all(abs(t[2] - 1.0) < 1e-4 for t in trace)         # the ring layer never drops out
        phases = [t[1] for t in trace]
        velocity = [b - a for a, b in zip(phases, phases[1:])]
        assert velocity[0] < 0 < velocity[-1]                      # inward, then outward
        assert min(abs(v) for v in velocity) < 0.1 * abs(velocity[0])      # passes a hover
        assert max(abs(b - a) for a, b in zip(velocity, velocity[1:])) < 0.25 * abs(velocity[0])

    def test_speaking_to_thinking_rings_arrive_already_outward(self):
        f = self.settle(VisualMode.LISTENING)
        trace = self.run(f, VisualMode.SPEAKING, 2.0)
        assert trace[-1][2] < 0.02                                  # rings gone
        trace = self.run(f, VisualMode.THINKING, 1.0)
        first = next(t for t in trace if t[2] > 0.05)
        assert first[0] > 0.95                                      # no inward->outward replay

    def test_shape_state_is_continuous_frame_to_frame(self):
        f = self.settle(VisualMode.LISTENING)
        prev = None
        for mode in (VisualMode.SPEAKING, VisualMode.THINKING, VisualMode.LISTENING):
            for t in self.run(f, mode, 1.0):
                if prev:
                    assert abs(t[2] - prev[2]) < 0.1 and abs(t[3] - prev[3]) < 0.1
                    if t[2] > 0.05 and prev[2] > 0.05:      # direction may re-seed while rings are invisible
                        assert abs(t[0] - prev[0]) < 0.1
                prev = t

    def test_ambient_colour_slides_teal_to_amber_and_ignores_hue(self):
        f = self.settle(VisualMode.LISTENING)
        amb, _ = f.layer_colors(0.0)
        assert all(abs(a - b) <= 3 for a, b in zip(amb, LISTENING_RGB))
        assert f.layer_colors(0.05, saturation=0.2)[0] == amb       # fixed hue
        self.run(f, VisualMode.THINKING, 0.2)
        mid, _ = f.layer_colors(0.0)
        assert mid != amb and mid != THINKING_RGB
        self.run(f, VisualMode.THINKING, 2.0)
        amb, _ = f.layer_colors(0.0)
        assert all(abs(a - b) <= 3 for a, b in zip(amb, THINKING_RGB))

    def test_speaking_colour_follows_hue_and_saturation(self):
        f = StateFader()
        assert f.layer_colors(0.0)[1] != f.layer_colors(0.05)[1]
        assert f.layer_colors(0.0, saturation=0.1)[1] != f.layer_colors(0.0, saturation=1.0)[1]

    def test_rim_colour_crossfades_through_intermediate_values(self):
        f = StateFader(fade_seconds=0.4)
        start = f.colors(0.0)[0]
        f.update(0.05, VisualMode.LISTENING)
        mid = f.colors(0.0)[0]
        assert mid != start and mid != LISTENING_RGB
