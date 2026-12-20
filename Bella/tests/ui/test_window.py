"""Headless Qt tests for the bubble, panel and window."""
import json
import math
import os
import signal
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import voice_visualizer as vv
import settings_store
from audio_processor import AudioProcessor
from bubble_widget import BubbleWidget
from endpoint_catalog import Catalog
from ripple_themes import THEMES, VoiceState, get_theme
from sound_modes import SoundModeDecider
from ui_settings import UiSettings
from voice_visualizer import VoiceVisualizerWindow
from wave_math import VisualMode


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def make_window(**kw):
    kw.setdefault("trace", False)
    kw.setdefault("load_catalog", False)
    kw.setdefault("persist", False)
    return VoiceVisualizerWindow(**kw)


def drive(b, seconds, level_fn=None, dt=1 / 60):
    """Step the bubble's animation by hand (deterministic, no timers)."""
    t = 0.0
    while t < seconds:
        if level_fn:
            v = level_fn(t)
            b._target_intensity = v
            b.set_bands([v * (0.45 + 0.55 * math.sin(t * (3 + i) + i) ** 2) for i in range(6)])
        b._advance(dt)
        t += dt


def speech(peak):
    """Deterministic speech-like level: syllables at ~1.4 Hz with varying loudness."""
    return lambda t: peak * (0.5 + 0.5 * math.sin(t * 9.0)) * (0.6 + 0.35 * math.sin(t * 2.3) ** 2)


def stepped(theme="stone_drops", mode=VisualMode.IDLE, size=200):
    b = BubbleWidget(UiSettings(size=size, theme=theme))
    b.show()
    b._timer.stop()
    b.set_mode(mode)
    return b


def snapshot(theme, mode, peak=0.0, seconds=2.6):
    b = stepped(theme, mode)
    drive(b, seconds, speech(peak) if mode is VisualMode.SPEAKING else None)
    img = b.grab().toImage()
    b.close()
    return img


def changed_pixels(a, b, thr=20):
    """How many sampled pixels inside the glass differ visibly between two frames."""
    n = 0
    for y in range(25, 175, 2):
        for x in range(25, 175, 2):
            if (x - 100) ** 2 + (y - 100) ** 2 > 75 ** 2:
                continue
            p, q = a.pixelColor(x, y), b.pixelColor(x, y)
            if max(abs(p.red() - q.red()), abs(p.green() - q.green()),
                   abs(p.blue() - q.blue())) > thr:
                n += 1
    return n


def mean_rgb(img):
    """Average colour of the visible (alpha-weighted) pixels of a QImage."""
    img = img.convertToFormat(img.Format.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.width(), 4)
    a = arr[..., 3].astype(float)
    return tuple((arr[..., i] * a).sum() / a.sum() for i in range(3))


@pytest.mark.parametrize("theme", list(THEMES))
class TestBubble:
    def test_renders_every_mode_with_visible_pixels(self, app, theme):
        for mode in VisualMode:
            img = snapshot(theme, mode, 0.8, seconds=1.0)
            assert img.width() == 200 and img.height() == 200
            assert img.pixelColor(100, 100).alpha() > 0           # sphere is drawn
            assert img.pixelColor(0, 0).alpha() == 0               # corners stay transparent

    def test_louder_speech_changes_the_picture_more(self, app, theme):
        silent = snapshot(theme, VisualMode.SPEAKING, 0.0)
        soft = snapshot(theme, VisualMode.SPEAKING, 0.35)
        loud = snapshot(theme, VisualMode.SPEAKING, 1.0)
        assert changed_pixels(loud, silent) > changed_pixels(soft, silent)
        assert changed_pixels(loud, silent) > 20

    def test_ambient_states_look_different_from_each_other_and_from_calm(self, app, theme):
        listening = snapshot(theme, VisualMode.LISTENING)
        loading = snapshot(theme, VisualMode.LOADING)
        calm = snapshot(theme, VisualMode.IDLE)
        assert changed_pixels(listening, loading) > 20
        assert changed_pixels(listening, calm) > 20 and changed_pixels(loading, calm) > 20

    def test_frame_paint_is_cheap(self, app, theme):
        b = stepped(theme, VisualMode.SPEAKING, size=400)
        drive(b, 1.0, speech(1.0))
        b.grab()  # warm the sphere cache
        n = 40
        t0 = time.perf_counter()
        for _ in range(n):
            drive(b, 1 / 30, speech(1.0))
            b.grab()
        per_frame_ms = (time.perf_counter() - t0) / n * 1000
        b.close()
        assert per_frame_ms < 30, f"{theme}: {per_frame_ms:.1f} ms per frame at 400px"


class TestBubbleColours:
    def test_listening_is_teal_loading_is_amber_speaking_is_rose(self, app):
        r, g, b = mean_rgb(snapshot("stone_drops", VisualMode.LISTENING))
        assert g > r and b > r * 0.9                              # teal
        r, g, b = mean_rgb(snapshot("stone_drops", VisualMode.LOADING))
        assert r > b and r > g * 0.9                              # amber
        r, g, b = mean_rgb(snapshot("stone_drops", VisualMode.SPEAKING, 1.0))
        assert r > g and r > b * 0.9                              # rose

    def test_mode_change_crossfades_over_frames(self, app):
        b = stepped()
        b.set_mode(VisualMode.LOADING)
        drive(b, 0.08)
        assert 0.0 < b._fader.loading < 0.95
        drive(b, 0.9)
        assert b._fader.loading > 0.95
        b.close()


class TestRibbonPath:
    """The ribbon theme's speaking look: the one-body morph, live in the
    bubble widget (ported from ribbon-work)."""

    def test_ambient_is_the_stone_drops_look(self):
        ribbon, stone = get_theme("ribbon"), get_theme("stone_drops")
        assert ribbon.ambient(0.3, 0.7, 1.0) == stone.ambient(0.3, 0.7, 1.0)
        assert ribbon.ambient(0.3, 0.0, 1.0) == stone.ambient(0.3, 0.0, 1.0)
        # the speaking layer is empty: the widget paints the body itself
        assert ribbon.speaking(VoiceState(), 1.0) == []

    def test_no_line_outside_speaking(self, app):
        b = stepped("ribbon", VisualMode.IDLE)
        drive(b, 1.0, speech(1.0))
        assert b._audio_extent == pytest.approx(0.0)
        b.close()

    def test_speaking_mode_expands_without_second_guessing(self, app):
        """The onset gate moved to the decider: mode SPEAKING already means
        her voice is audible on the output tap, so the bubble trusts the
        mode — a flat wave, but the line is there (pauses inside the
        decider's hold must not drop it)."""
        b = stepped("ribbon", VisualMode.SPEAKING)
        drive(b, 1.0, lambda t: 0.0)
        assert b._audio_extent > 0.9
        b.close()

    def test_the_line_holds_through_silence_while_speaking(self, app):
        """Expand on SPEAKING, then hold for the whole mode — pauses
        flatten the wave, they do not retract the line (Bella's
        inter-chunk gaps must not drop it)."""
        b = stepped("ribbon", VisualMode.SPEAKING)
        drive(b, 0.5, speech(1.0))
        assert b._audio_extent > 0.9                  # expanded
        drive(b, 5.0, lambda t: 0.0)                  # long silence mid-turn
        assert b._audio_extent > 0.9                  # still holding
        b.close()

    def test_leaving_speaking_retracts(self, app):
        """The decider only leaves SPEAKING after its silence hold has
        elapsed, so the retract starts as soon as the mode leaves."""
        b = stepped("ribbon", VisualMode.SPEAKING)
        drive(b, 0.5, speech(1.0))
        b.set_mode(VisualMode.IDLE)
        drive(b, 2.0, lambda t: 0.0)      # ploop retract
        assert b._audio_extent < 0.01
        b.close()

    def test_body_renders_while_speaking(self, app):
        b = stepped("ribbon", VisualMode.SPEAKING, size=200)
        drive(b, 1.0, speech(1.0))
        img = b.grab().toImage()
        b.close()
        # the extended line crosses the glass centre row with opaque ink
        row = [img.pixelColor(x, 100).alpha() for x in range(40, 160, 4)]
        assert max(row) > 200

    def test_overlap_shows_both_theme_layers(self, app):
        """Both channels active at once: the theme renders its own
        speaking layer (her) and its own listening layer (the user)
        together — no borrowed overlay."""
        def teal_pixels(img):
            """Teal (the listening layer) is green/blue-dominant; her
            speaking rose is red-dominant.  Alpha-composited over the dark
            glass the absolute values dim, so compare channels."""
            n = 0
            for y in range(25, 175, 2):
                for x in range(25, 175, 2):
                    if (x - 100) ** 2 + (y - 100) ** 2 > 75 ** 2:
                        continue
                    c = img.pixelColor(x, y)
                    if (c.alpha() > 100 and c.green() > c.red() + 30
                            and c.green() > 110 and c.blue() > 100):
                        n += 1
            return n

        b = stepped("ribbon", VisualMode.SPEAKING, size=200)
        drive(b, 1.0, speech(1.0))
        b.set_channels(True, False, False)      # her channel only
        drive(b, 1.0, speech(1.0))               # let the fader settle
        assert teal_pixels(b.grab().toImage()) == 0
        b.set_channels(True, True, False)       # the user talks over her
        drive(b, 1.0, speech(1.0))
        assert teal_pixels(b.grab().toImage()) > 0
        b.close()

    def test_hue_coupling_tints_her_wave_toward_teal(self, app):
        """The demo experiment: with hue_coupling on and the user channel
        loud, her speaking colour shifts toward the listening teal."""
        def band_max_green(img):
            """Max green over the band her wave crosses (the line is thin
            and antialiased, so scan a band, not one row).  Untinted rose
            tops out near 92; the tint pushes full-coverage pixels to ~170."""
            return max(img.pixelColor(x, y).green()
                       for x in range(40, 160, 2) for y in range(85, 116))

        def render(tint, user):
            # hue_speed 0 freezes the time-based hue drift so only the
            # coupling can move the colour
            b = BubbleWidget(UiSettings(size=200, theme="ribbon", hue_speed=0.0))
            b.show()
            b._timer.stop()
            b.set_mode(VisualMode.SPEAKING)
            drive(b, 1.5, speech(1.0))
            b.hue_coupling = tint
            b.set_user_intensity(user)
            drive(b, 0.5, speech(1.0))
            img = b.grab().toImage()
            b.close()
            return img

        base = band_max_green(render(0.0, 0.0))
        tinted = band_max_green(render(0.6, 1.0))
        assert base < 120
        assert tinted > base + 40


class TestThemes:
    def test_stone_drops_is_the_default_theme(self, app):
        assert UiSettings().theme == "stone_drops"
        b = BubbleWidget(UiSettings())
        assert b.theme_key == "stone_drops"
        b.close()

    def test_switching_theme_is_live_and_unknown_themes_fall_back(self, app):
        b = stepped()
        for key in THEMES:
            b.apply_settings(UiSettings(theme=key))
            assert b.theme_key == key
            b.grab()
        b.apply_settings(UiSettings(theme="nonsense"))
        assert b.theme_key == "stone_drops"
        b.close()

    def test_themes_look_different_from_each_other(self, app):
        shots = {k: snapshot(k, VisualMode.SPEAKING, 1.0) for k in THEMES}
        keys = list(THEMES)
        for i, a in enumerate(keys):
            for c in keys[i + 1:]:
                assert changed_pixels(shots[a], shots[c]) > 40, (a, c)

    def test_bands_reach_the_spectrum_pond(self, app):
        flat, raised = stepped("spectrum_pond", VisualMode.SPEAKING), stepped("spectrum_pond", VisualMode.SPEAKING)
        for b, bands in ((flat, [0.0] * 6), (raised, [0, 0, 0, 0, 0, 1.0])):
            b._target_intensity = 0.8
            b.set_bands(bands)
            for _ in range(60):
                b._advance(1 / 60)
        assert changed_pixels(flat.grab().toImage(), raised.grab().toImage()) > 10
        flat.close()
        raised.close()


class TestWindow:
    def test_panel_slides_open_and_closed(self, app):
        w = make_window(settings=UiSettings(size=200))
        w.show()
        pump(app, 0.1)
        closed_width = w.width()
        assert closed_width == 200 and not w.panel_open
        w.toggle_panel()
        pump(app, 0.5)
        assert w.panel_open and w.width() == 200 + 8 + vv.PANEL_WIDTH
        w.toggle_panel()
        pump(app, 0.5)
        assert not w.panel_open and w.width() == closed_width
        w.close()

    def test_slider_changes_reach_bubble_and_window(self, app):
        w = make_window()
        w.show()
        slider, _ = w.panel._rows["size"]
        slider.setValue(300)
        pump(app, 0.1)
        assert w.settings.size == 300 and w.bubble.width() == 300
        slider, _ = w.panel._rows["opacity"]
        slider.setValue(50)
        assert w.settings.opacity == pytest.approx(0.5)
        assert w.windowOpacity() == pytest.approx(0.5, abs=0.02)
        w.close()

    def test_always_on_top_toggle(self, app):
        w = make_window(settings=UiSettings(always_on_top=True))
        w.show()
        assert w.windowFlags() & vv.Qt.WindowType.WindowStaysOnTopHint
        w.panel._top.setChecked(False)
        assert not (w.windowFlags() & vv.Qt.WindowType.WindowStaysOnTopHint)
        assert w.isVisible()
        w.close()

    def test_settings_are_persisted(self, app, tmp_path, monkeypatch):
        path = tmp_path / "ui.json"
        monkeypatch.setenv("BELLA_UI_SETTINGS", str(path))
        w = make_window(persist=True, settings=UiSettings())
        w.show()
        w.panel._rows["size"][0].setValue(250)
        pump(app, vv.SAVE_DEBOUNCE_MS / 1000 + 0.3)
        assert json.loads(path.read_text())["size"] == 250
        w.close()

    def test_trace_only_decides_loading(self, app, tmp_path, monkeypatch):
        """The engine's trace decides LOADING (boot/warmup) and nothing
        else: every other mode comes from the sound channels."""
        trace = tmp_path / "trace.jsonl"
        monkeypatch.setenv("BELLA_TRACE_FILE", str(trace))
        w = make_window(trace=True)
        w._decider = SoundModeDecider(output_onset_s=0.1, output_hold_s=0.3,
                                     mic_hold_s=0.2)
        w.show()
        assert w.mode is VisualMode.LOADING          # boots into loading
        trace.write_text(json.dumps({"kind": "state", "state": "WARMUP"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.LOADING
        with open(trace, "a") as f:
            f.write(json.dumps({"kind": "state", "state": "LISTENING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE             # engine ready, no sound: rest
        with open(trace, "a") as f:
            # engine states no longer drive the modes: SPEAKING in the
            # trace with silent output changes nothing
            f.write(json.dumps({"kind": "state", "state": "SPEAKING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE
        w.set_voice_intensity(0.6)                   # but sound does
        pump(app, 0.3)
        assert w.mode is VisualMode.SPEAKING
        w.set_voice_intensity(0.0)
        pump(app, 0.5)
        assert w.mode is VisualMode.IDLE
        trace.write_text("")                       # new engine run truncates the file
        pump(app, 0.35)
        assert w.mode is VisualMode.LOADING         # warming up again
        w.close()

    def test_listening_comes_from_the_mic_not_the_trace(self, app, tmp_path, monkeypatch):
        """The LISTENING look is the 'I hear you' feedback: it comes on
        only while the mic tap hears the user — the recorder's VAD events
        in the trace no longer drive it."""
        trace = tmp_path / "trace.jsonl"
        monkeypatch.setenv("BELLA_TRACE_FILE", str(trace))
        w = make_window(trace=True)
        w._decider = SoundModeDecider(output_onset_s=0.1, output_hold_s=0.3,
                                     mic_hold_s=0.2)
        w.show()
        trace.write_text(json.dumps({"kind": "state", "state": "LISTENING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE             # mic open, user silent: rest
        with open(trace, "a") as f:
            f.write(json.dumps({"kind": "user_speech", "active": True}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE             # trace VAD events: ignored
        w.set_mic_intensity(0.5)                     # the mic tap hears the user
        pump(app, 0.3)
        assert w.mode is VisualMode.LISTENING
        w.set_mic_intensity(0.0)
        pump(app, 0.15)
        assert w.mode is VisualMode.LISTENING        # hold bridges word gaps
        pump(app, 0.3)
        assert w.mode is VisualMode.IDLE             # and stops: back to rest
        w.close()

    def test_without_engine_loud_audio_means_speaking(self, app, tmp_path, monkeypatch):
        monkeypatch.setenv("BELLA_TRACE_FILE", str(tmp_path / "absent.jsonl"))
        w = make_window(trace=False)                 # no engine: sound rules from boot
        w._decider = SoundModeDecider(output_onset_s=0.1, output_hold_s=0.3,
                                     mic_hold_s=0.2)
        w.show()
        pump(app, 0.1)
        assert w.mode is VisualMode.IDLE
        w.set_voice_intensity(0.6)
        pump(app, 0.3)
        assert w.mode is VisualMode.SPEAKING
        w.set_voice_intensity(0.0)
        pump(app, 0.5)
        assert w.mode is VisualMode.IDLE
        w.close()

    def test_echo_gain_mutes_the_mic_channel(self, app):
        """The echo gate scales the mic level before it reaches the
        decider, and the decider's mic latch drives the bubble's
        listening layer."""
        w = make_window(trace=False)
        w._decider = SoundModeDecider(output_onset_s=0.1, output_hold_s=0.3,
                                     mic_hold_s=0.2)
        w.show()
        pump(app, 0.1)
        w.set_mic_intensity(0.5)
        w.set_echo_gain(0.0)                  # gate: all echo, no user
        pump(app, 0.3)
        assert w.mode is VisualMode.IDLE
        assert not w.bubble._mic_active
        w.set_echo_gain(1.0)                  # gate opens: really the user
        pump(app, 0.3)
        assert w.mode is VisualMode.LISTENING
        assert w.bubble._mic_active
        w.close()

    def test_catalog_populates_pickers_and_keeps_current(self, app):
        w = make_window()
        w.panel.set_catalog(Catalog(chat_model="b", chat_models=["a", "c"], tts_voice="v1",
                                    voices=["v1", "v2"], base_url="http://h:1/v1", reachable=True))
        items = [w.panel._model.itemText(i) for i in range(w.panel._model.count())]
        assert items == ["b", "a", "c"] and w.panel._model.currentText() == "b"
        assert w.panel._voice.currentText() == "v1"
        assert w.panel._model.isEnabled()
        w.panel.set_catalog(Catalog())             # endpoint down: no crash
        assert not w.panel._model.isEnabled()      # nothing to choose from
        w.close()


class TestExit:
    def test_does_not_signal_an_unrelated_parent(self, app, monkeypatch):
        sent = []
        monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))
        monkeypatch.setattr(vv, "_is_engine_process", lambda pid: False)
        w = make_window()
        w.show()
        w.exit_all()
        assert sent == []

    def test_signals_the_engine_parent(self, app, monkeypatch):
        sent = []
        monkeypatch.setattr(os, "kill", lambda pid, sig: sent.append((pid, sig)))
        monkeypatch.setattr(os, "getppid", lambda: 4242)
        monkeypatch.setattr(vv, "_is_engine_process", lambda pid: pid == 4242)
        w = make_window()
        w.show()
        w.exit_all()
        assert sent == [(4242, signal.SIGTERM)]
        assert not w.isVisible()


class TestAudioProcessor:
    def test_emits_intensity_for_loud_audio(self, app):
        proc = AudioProcessor(smoothing_factor=0.0, update_interval_ms=10)
        got = []
        proc.intensity_updated.connect(got.append)
        proc.start()
        proc.add_audio_chunk((0.3 * np.sin(np.linspace(0, 100, 2048))).astype(np.float32))
        pump(app, 0.15)
        proc.stop()
        assert got and max(got) > 0.5

    def test_emits_frequency_bands_with_the_right_band_lit(self, app):
        proc = AudioProcessor(smoothing_factor=0.0, update_interval_ms=10)
        bands = []
        proc.bands_updated.connect(bands.append)
        proc.start()
        t = np.arange(2400) / 48000
        proc.add_audio_chunk((0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32))   # low-mid tone
        pump(app, 0.15)
        proc.stop()
        loud = [b for b in bands if max(b) > 0.5]
        assert loud and len(loud[0]) == 6
        assert int(np.argmax(loud[0])) == 1 and all(0.0 <= x <= 1.0 for x in loud[0])

    def test_bands_fade_out_in_silence(self, app):
        proc = AudioProcessor(smoothing_factor=0.5, update_interval_ms=10)
        bands = []
        proc.bands_updated.connect(bands.append)
        proc.start()
        t = np.arange(2400) / 48000
        proc.add_audio_chunk((0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32))
        pump(app, 0.1)
        pump(app, 0.6)                       # silence
        proc.stop()
        assert max(bands[-1]) < 0.05


class TestPickers:
    CAT = Catalog(chat_model="m1", chat_models=["m1", "m2"], tts_voice="v1",
                  voices=["v1", "v2", "v3"], profiles=["Bella", "Sage"],
                  active_profile="Bella", base_url="http://h:1/v1", reachable=True)

    def pick(self, box, text):
        box.setCurrentText(text)
        box.activated.emit(box.currentIndex())

    def _open(self, w, app):
        w.set_panel_open(True)
        pump(app, 0.4)

    def test_pick_shows_apply_for_that_setting_only(self, app):
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        assert not w.panel._voice_apply.isVisible()
        self.pick(w.panel._voice, "v2")
        pump(app, 0.05)
        assert w.panel._voice_apply.isVisible()
        assert not w.panel._model_apply.isVisible()
        assert not w.panel._persona_apply.isVisible()
        assert not w.panel._persona_warn.isVisible()
        assert w.panel._discard.isVisible()
        w.close()

    def test_apply_commits_each_setting(self, app, monkeypatch, tmp_path):
        monkeypatch.setattr(settings_store, "SETTINGS", tmp_path / "settings.json")
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._voice, "v2")
        self.pick(w.panel._model, "m2")
        w.panel._voice_apply.click()
        w.panel._model_apply.click()
        pump(app, 0.1)
        saved = json.loads((tmp_path / "settings.json").read_text())
        assert saved["voice"] == "v2" and saved["chat_model"] == "m2"
        assert w.panel._voice.currentText() == "v2"
        assert w.panel._model.currentText() == "m2"
        assert not w.panel._voice_apply.isVisible()
        assert not w.panel._model_apply.isVisible()
        assert w.panel.pending.is_empty
        w.close()

    def test_choosing_the_current_value_clears_the_pick(self, app):
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._voice, "v2")
        pump(app, 0.05)
        assert w.panel._voice_apply.isVisible()
        self.pick(w.panel._voice, "v1")
        assert w.panel.pending.is_empty
        assert not w.panel._voice_apply.isVisible()
        w.close()

    def test_persona_apply_restarts_and_warns_inline(self, app, monkeypatch, tmp_path):
        monkeypatch.setattr(settings_store, "SETTINGS", tmp_path / "settings.json")
        restarts = []
        monkeypatch.setattr(vv, "_restart", lambda: restarts.append(1))
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._persona, "Sage")
        pump(app, 0.05)
        assert w.panel._persona_apply.isVisible()
        assert w.panel._persona_warn.isVisible()
        w.panel._persona_apply.click()
        pump(app, 0.1)
        saved = json.loads((tmp_path / "settings.json").read_text())
        assert saved["persona"] == "Sage"
        assert restarts == [1]
        assert w.panel._persona.currentText() == "Sage"
        assert not w.panel._persona_apply.isVisible()
        assert not w.panel._persona_warn.isVisible()
        w.close()

    def test_discard_restores_pickers(self, app):
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._model, "m2")
        w.panel._discard.click()
        assert w.panel.pending.is_empty
        assert w.panel._model.currentText() == "m1"
        assert not w.panel._model_apply.isVisible()
        assert not w.panel._discard.isVisible()
        w.close()

    def test_catalog_refresh_keeps_the_users_pick(self, app):
        """The endpoint list arrives asynchronously, after the user may have chosen."""
        w = make_window()
        w.show()
        self._open(w, app)
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._voice, "v3")
        w.panel.set_catalog(self.CAT)
        assert w.panel._voice.currentText() == "v3"
        assert w.panel._voice_apply.isVisible()
        w.close()

    def test_nothing_is_written_to_disk(self, app, tmp_path, monkeypatch):
        path = tmp_path / "ui.json"
        monkeypatch.setenv("BELLA_UI_SETTINGS", str(path))
        w = make_window(persist=True)
        w.show()
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._model, "m2")
        pump(app, vv.SAVE_DEBOUNCE_MS / 1000 + 0.2)
        w.close()
        saved = path.read_text() if path.exists() else ""
        assert "m2" not in saved

    def test_tooltip_is_per_setting(self, app):
        w = make_window()
        w.show()
        w.panel.set_catalog(self.CAT)
        assert w.panel._voice.toolTip() == "Applies on the next reply"
        assert w.panel._model.toolTip() == "Applies on the next reply"
        assert w.panel._persona.toolTip() == "Starts a new session"
        w.close()


class TestThemeSelection:
    def pick_theme(self, w, label):
        box = w.panel._theme
        box.setCurrentIndex(box.findText(label))
        box.activated.emit(box.currentIndex())

    def test_panel_lists_all_themes_with_stone_drops_selected(self, app):
        w = make_window()
        box = w.panel._theme
        assert [box.itemText(i) for i in range(box.count())] == [t.label for t in THEMES.values()]
        assert box.currentData() == "stone_drops"
        assert all(box.itemData(i, vv.Qt.ItemDataRole.ToolTipRole) for i in range(box.count()))
        w.close()

    def test_picking_a_theme_applies_live_and_persists(self, app, tmp_path, monkeypatch):
        path = tmp_path / "ui.json"
        monkeypatch.setenv("BELLA_UI_SETTINGS", str(path))
        w = make_window(persist=True, settings=UiSettings())
        w.show()
        self.pick_theme(w, "Dot ripple field")
        assert w.settings.theme == "dot_field" and w.bubble.theme_key == "dot_field"
        pump(app, vv.SAVE_DEBOUNCE_MS / 1000 + 0.3)
        assert json.loads(path.read_text())["theme"] == "dot_field"
        w.close()
        again = make_window(persist=False, settings=vv.load_settings(path))
        assert again.bubble.theme_key == "dot_field"
        assert again.panel._theme.currentData() == "dot_field"
        again.close()

    def test_theme_choice_does_not_touch_pending_engine_changes(self, app):
        w = make_window()
        self.pick_theme(w, "Spectrum pond")
        assert w.panel.pending.is_empty
        w.close()

    def test_context_menu_has_a_theme_submenu(self, app):
        w = make_window()
        w.show()
        menu = w._build_menu()
        theme_menu = next(a.menu() for a in menu.actions() if a.text() == "Theme")
        labels = [a.text() for a in theme_menu.actions()]
        assert labels == [t.label for t in THEMES.values()]
        assert [a.text() for a in theme_menu.actions() if a.isChecked()] == ["Stone drops"]
        next(a for a in theme_menu.actions() if a.text() == "Radial timeline").trigger()
        assert w.settings.theme == "radial_timeline" and w.bubble.theme_key == "radial_timeline"
        w.close()

    def test_context_menu_has_a_hue_coupling_submenu(self, app):
        w = make_window()
        w.show()
        menu = w._build_menu()
        coup = next(a.menu() for a in menu.actions() if a.text() == "Hue coupling")
        assert [a.text() for a in coup.actions()] == ["Off", "Subtle", "Medium", "Strong"]
        assert [a.text() for a in coup.actions() if a.isChecked()] == ["Off"]
        next(a for a in coup.actions() if a.text() == "Strong").trigger()
        assert w.settings.hue_coupling == 0.8
        assert w.bubble.hue_coupling == 0.8     # applied live to the bubble
        w.close()

    def test_window_forwards_bands_to_the_bubble(self, app):
        w = make_window()
        w.set_voice_bands([0.1] * 6)
        assert w.bubble._bands == [0.1] * 6
        w.close()
