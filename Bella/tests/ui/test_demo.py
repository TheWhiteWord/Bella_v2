"""Headless tests for the assessment demo (demo.py)."""
import pytest
from PySide6.QtWidgets import QApplication

import demo
from ripple_themes import THEMES
from wave_math import VisualMode


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class TestMicSource:
    def test_explicit_env_wins(self, monkeypatch):
        monkeypatch.setenv("BELLA_DEMO_SOURCE", "my.mic")
        assert demo.detect_mic_source(log=lambda *a: None) == "my.mic"

    def test_auto_detection_never_raises(self, monkeypatch):
        monkeypatch.delenv("BELLA_DEMO_SOURCE", raising=False)
        src = demo.detect_mic_source(log=lambda *a: None)
        assert src is None or isinstance(src, str)

    def test_monitor_sources_are_rejected(self, monkeypatch):
        """A .monitor carries Bella's own output, not the user's voice."""
        import subprocess

        class FakeOutput:
            def __init__(self, text):
                self._text = text

            def decode(self):
                return self._text

        def fake_output(cmd, timeout=None):
            if "get-default-source" in cmd:
                return FakeOutput("alsa_output.foo.analog-stereo.monitor\n")
            return FakeOutput("0\talsa_input.foo.mic\talsa_input.foo.mic\t\trunning\n"
                              "1\talsa_output.foo.monitor\talsa_output.foo.monitor\t\trunning\n")

        monkeypatch.setattr(subprocess, "check_output", fake_output)
        assert demo.detect_mic_source(log=lambda *a: None) == "alsa_input.foo.mic"


class TestSyntheticVoice:
    def test_word_like_and_bounded(self):
        vals = [demo.syllable_target(t * 0.03) for t in range(500)]
        assert all(0.0 <= v <= 1.0 for v in vals)
        assert max(vals) > 0.8          # the voice rises to a peak
        assert min(vals) == 0.0        # and falls back to silence


class TestControls:
    def test_speaking_sits_between_the_other_two(self, app):
        c = demo.DemoControls(mic_source=None)
        order = [m for m, _ in c.buttons()]
        assert order.index(VisualMode.SPEAKING) == 1
        assert order == [VisualMode.LOADING, VisualMode.SPEAKING,
                         VisualMode.LISTENING]

    def test_every_theme_has_a_button(self, app):
        c = demo.DemoControls(mic_source=None)
        assert [k for k, _ in c.theme_buttons()] == list(THEMES)

    def test_selecting_a_mode_emits_and_highlights(self, app):
        c = demo.DemoControls(mic_source=None)
        caught = []
        c.mode_selected.connect(caught.append)
        c.buttons()[2][1].click()      # Listening
        assert caught[-1] is VisualMode.LISTENING
        assert c.buttons()[2][1].isChecked()
        assert not c.buttons()[0][1].isChecked()

    def test_selecting_a_theme_emits_and_highlights(self, app):
        c = demo.DemoControls(mic_source=None)
        caught = []
        c.theme_selected.connect(caught.append)
        c.theme_buttons()[1][1].click()
        assert caught[-1] == list(THEMES)[1]
        assert c.theme_buttons()[1][1].isChecked()
        assert not c.theme_buttons()[0][1].isChecked()

    def test_cycle_theme_wraps_around(self, app):
        c = demo.DemoControls(mic_source=None, theme=list(THEMES)[-1])
        caught = []
        c.theme_selected.connect(caught.append)
        c.cycle_theme()
        assert caught[-1] == list(THEMES)[0]

    def test_manual_pick_stops_the_auto_cycle(self, app):
        c = demo.DemoControls(mic_source=None)
        c.set_auto(True)
        c.select(VisualMode.SPEAKING)
        assert not c.auto_on()
        caught = []
        c.auto_toggled.connect(caught.append)
        c.set_auto(True)
        assert c.auto_on() and caught == [True]

    def test_mic_toggle_disabled_without_a_source(self, app):
        c = demo.DemoControls(mic_source=None)
        assert not c._mic.isEnabled()
        c = demo.DemoControls(mic_source="some.mic")
        assert c._mic.isEnabled() and c._mic.isChecked()

    def test_mic_toggle_emits(self, app):
        c = demo.DemoControls(mic_source="some.mic")
        caught = []
        c.mic_toggled.connect(caught.append)
        c._mic.setChecked(False)
        c._mic.setChecked(True)
        assert caught == [False, True]

    def test_overspeak_sliders_hidden_until_enabled(self, app):
        c = demo.DemoControls(mic_source=None)
        assert not c.overspeak_on()
        assert c._sliders.isHidden()
        c.set_overspeak(True)
        assert c.overspeak_on() and not c._sliders.isHidden()

    def test_overspeak_scales_poll_the_sliders(self, app):
        c = demo.DemoControls(mic_source=None)
        c._her_slider.setValue(40)
        c._you_slider.setValue(90)
        assert c.her_scale() == pytest.approx(0.4)
        assert c.you_scale() == pytest.approx(0.9)
        assert c.tint_on()                      # hue tint defaults on

    def test_user_voice_is_a_different_rhythm(self):
        """The two mocked channels must be visibly independent."""
        hers = [demo.syllable_target(t * 0.03) for t in range(200)]
        yours = [demo.user_target(t * 0.03) for t in range(200)]
        assert all(0.0 <= v <= 1.0 for v in yours)
        assert max(yours) > 0.8 and min(yours) == 0.0
        assert hers != yours
