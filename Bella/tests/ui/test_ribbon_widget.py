# Preserved from ribbon-work (DORMANT suite): tests for RibbonBubbleWidget
# (bubble_widget.py).  Window-level tests that assert behavior main
# intentionally changed are kept but skipped.  Integration deferred.

"""Headless Qt tests for the bubble, panel and window."""
import json
import os
import signal
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import voice_visualizer as vv
from audio_processor import AudioProcessor
from bubble_widget import RibbonBubbleWidget
from endpoint_catalog import Catalog
from ui_settings import UiSettings
from voice_visualizer import VoiceVisualizerWindow
from wave_math import TURN_SILENCE_SECONDS, VisualMode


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


def mean_rgb(img):
    """Average colour of the visible (alpha-weighted) pixels of a QImage."""
    img = img.convertToFormat(img.Format.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.width(), 4)
    a = arr[..., 3].astype(float)
    return tuple((arr[..., i] * a).sum() / a.sum() for i in range(3))


def render(app, mode, intensity=0.0, seconds=1.0):
    b = RibbonBubbleWidget(UiSettings(size=200))
    b.show()
    b.set_mode(mode)
    b._target_intensity = b._intensity = intensity
    pump(app, seconds)
    img = b.grab().toImage()
    b.close()
    return img


def pin_reach(b, ext):
    """Pin the wave reach (the one body shares it) for a pixel grab."""
    b._audio_extent = ext


class TestBubble:
    def test_renders_every_mode_with_visible_pixels(self, app):
        for mode in VisualMode:
            img = render(app, mode, 0.5, seconds=0.3)
            assert img.width() == 200 and img.height() == 200
            assert img.pixelColor(100, 100).alpha() > 0          # sphere is drawn
            assert img.pixelColor(0, 0).alpha() == 0              # corners stay transparent

    def test_listening_is_teal_and_idle_is_amber(self, app):
        r, g, b = mean_rgb(render(app, VisualMode.LISTENING))
        assert g > r and b > r * 0.9                              # teal: green/blue over red
        r, g, b = mean_rgb(render(app, VisualMode.IDLE))
        assert r > b and r > g * 0.9                              # amber: red/yellow over blue
        # speaking: the ribbon is a thin stroke now, too few pixels to move
        # a whole-image mean — sample the ribbon's own bright pixels in the
        # central band (the border ring never enters this window)
        img = render(app, VisualMode.SPEAKING, 0.6)
        img = img.convertToFormat(img.Format.Format_RGBA8888)
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
            img.height(), img.width(), 4).astype(float)
        band = arr[60:140, 20:180]
        bright = band[..., :3].sum(axis=2) > 300
        assert bright.any()
        r, g, b = (band[..., i][bright].mean() for i in range(3))
        assert r > g and r > b                                    # coral

    def test_louder_voice_draws_more_ribbon(self, app):
        # 1.2 s: the idle->speaking morph (gather + expand) must finish first
        quiet = render(app, VisualMode.SPEAKING, 0.05, seconds=1.2)
        loud = render(app, VisualMode.SPEAKING, 0.95, seconds=1.2)

        def lit_rows(img):
            rows = 0
            for y in range(40, 160):
                px = [img.pixelColor(x, y) for x in range(20, 180, 2)]
                if any(c.red() > 150 and c.green() < 140 for c in px):
                    rows += 1
            return rows
        assert lit_rows(loud) > lit_rows(quiet) + 20

    def test_mode_change_crossfades_over_frames(self, app):
        b = RibbonBubbleWidget(UiSettings())
        b.show()
        b.set_mode(VisualMode.LISTENING)
        pump(app, 0.8)                  # settle inward first
        b.set_mode(VisualMode.IDLE)
        pump(app, 0.08)
        assert 0.0 < b._fader.outward < 0.95
        pump(app, 0.8)
        assert b._fader.outward > 0.95
        b.close()

    def test_frame_paint_is_cheap(self, app):
        b = RibbonBubbleWidget(UiSettings(size=400))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._intensity = 0.8
        b.grab()  # warm the sphere cache
        n = 60
        t0 = time.perf_counter()
        for _ in range(n):
            b.grab()
        per_frame_ms = (time.perf_counter() - t0) / n * 1000
        b.close()
        assert per_frame_ms < 25, f"{per_frame_ms:.1f} ms per frame at 400px"


class TestMorphRendering:
    def render_at(self, from_mode, to_mode, seconds):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b._timer.stop()                       # step time by hand: fully deterministic
        b.set_mode(from_mode)
        b._target_intensity = b._intensity = 0.6 if from_mode is VisualMode.SPEAKING else 0.0
        for _ in range(180):
            b._advance(1 / 60)
        b.set_mode(to_mode)
        b._target_intensity = b._intensity = 0.6 if to_mode is VisualMode.SPEAKING else 0.0
        for _ in range(int(seconds * 60)):
            b._advance(1 / 60)
        img = b.grab().toImage()
        b.close()
        return img

    def lit_pixels(self, img):
        """Count bright pixels well inside the glass (the animated shape, not the outer ring)."""
        n = 0
        for y in range(25, 175, 2):
            for x in range(25, 175, 2):
                if (x - 100) ** 2 + (y - 100) ** 2 > 75 ** 2:
                    continue
                c = img.pixelColor(x, y)
                if max(c.red(), c.green(), c.blue()) > 110:
                    n += 1
        return n

    def test_midway_is_just_a_point_between_rings_and_ribbon(self, app):
        rings = self.lit_pixels(self.render_at(VisualMode.LISTENING, VisualMode.LISTENING, 0.0))
        point = self.lit_pixels(self.render_at(VisualMode.LISTENING, VisualMode.SPEAKING, 0.32))
        wave = self.lit_pixels(self.render_at(VisualMode.LISTENING, VisualMode.SPEAKING, 1.2))
        assert 10 < point < 0.1 * rings        # a dot: no rings, no ribbon yet
        assert point < 0.1 * wave

    def test_point_sits_at_the_centre(self, app):
        img = self.render_at(VisualMode.SPEAKING, VisualMode.IDLE, 0.4)
        assert max(img.pixelColor(100, 100).red(), img.pixelColor(100, 100).green()) > 150

    def test_stepping_is_deterministic(self, app):
        a = self.render_at(VisualMode.IDLE, VisualMode.SPEAKING, 0.5)
        b = self.render_at(VisualMode.IDLE, VisualMode.SPEAKING, 0.5)
        assert a == b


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

    @pytest.mark.skip(reason="ribbon-era window behavior: THINKING mapped to IDLE; "
                             "the live window (patch 0005) gives THINKING its own mode. "
                             "Kept as documentation of the dormant mapping.")
    def test_trace_file_drives_mode(self, app, tmp_path, monkeypatch):
        trace = tmp_path / "trace.jsonl"
        monkeypatch.setenv("BELLA_TRACE_FILE", str(trace))
        w = make_window(trace=True)
        w.show()
        trace.write_text(json.dumps({"kind": "state", "state": "LISTENING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.LISTENING
        with open(trace, "a") as f:
            # the engine's THINKING maps to IDLE (no separate thinking state)
            f.write(json.dumps({"kind": "state", "state": "THINKING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE and w.bubble.mode is VisualMode.IDLE
        with open(trace, "a") as f:
            f.write(json.dumps({"kind": "state", "state": "SPEAKING"}) + "\n")
        pump(app, 0.35)
        assert w.mode is VisualMode.SPEAKING
        trace.write_text("")                       # new engine run truncates the file
        pump(app, 0.35)
        assert w.mode is VisualMode.IDLE
        w.close()

    @pytest.mark.skip(reason="ribbon-era window behavior: loud audio without a trace "
                             "meant SPEAKING with a turn-hold silence latch; the live "
                             "window (patch 0005) drives voice from the engine instead. "
                             "The turn-hold fallback is preserved dormant in "
                             "voice_visualizer.set_voice_intensity.")
    def test_without_trace_loud_audio_means_speaking(self, app, tmp_path, monkeypatch):
        monkeypatch.setenv("BELLA_TRACE_FILE", str(tmp_path / "absent.jsonl"))
        w = make_window(trace=True)
        w.show()
        w.set_voice_intensity(0.6)
        assert w.bubble.mode is VisualMode.SPEAKING
        w.set_voice_intensity(0.0)       # a short pause: the turn holds
        assert w.bubble.mode is VisualMode.SPEAKING
        w._last_voice_t = 0.0            # simulate a long silence
        w.set_voice_intensity(0.0)
        assert w.bubble.mode is VisualMode.IDLE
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


class TestPickers:
    CAT = Catalog(chat_model="m1", chat_models=["m1", "m2"], tts_voice="v1",
                  voices=["v1", "v2", "v3"], profiles=["Bella", "Sage"],
                  active_profile="Bella", base_url="http://h:1/v1", reachable=True)

    def pick(self, box, text):
        box.setCurrentText(text)
        box.activated.emit(box.currentIndex())

    def test_pick_creates_session_only_pending_change(self, app):
        w = make_window()
        w.show()
        w.set_panel_open(True)
        pump(app, 0.4)
        seen = []
        w.pending_changed.connect(seen.append)
        w.panel.set_catalog(self.CAT)
        assert w.panel._notice_box.isHidden()
        self.pick(w.panel._model, "m2")
        self.pick(w.panel._persona, "Sage")
        assert w.panel.pending.to_dict() == {"BELLA_CHAT_MODEL": "m2", "profile": "Sage"}
        pump(app, 0.1)
        assert w.panel._notice_box.isVisible()           # really on screen
        assert "restart" in w.panel._notice.text().lower()
        assert "m2" in w.panel._notice.text() and "Sage" in w.panel._notice.text()
        assert seen and seen[-1].chat_model == "m2"
        w.close()

    def test_choosing_the_current_value_clears_the_pick(self, app):
        w = make_window()
        w.show()
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._voice, "v2")
        assert not w.panel.pending.is_empty
        self.pick(w.panel._voice, "v1")
        assert w.panel.pending.is_empty and w.panel._notice_box.isHidden()
        w.close()

    def test_discard_restores_pickers(self, app):
        w = make_window()
        w.show()
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._model, "m2")
        w.panel._discard.click()
        assert w.panel.pending.is_empty
        assert w.panel._model.currentText() == "m1"
        assert w.panel._notice_box.isHidden()
        w.close()

    def test_catalog_refresh_keeps_the_users_pick(self, app):
        """The endpoint list arrives asynchronously, after the user may have chosen."""
        w = make_window()
        w.show()
        w.panel.set_catalog(self.CAT)
        self.pick(w.panel._voice, "v3")
        w.panel.set_catalog(self.CAT)
        assert w.panel._voice.currentText() == "v3"
        assert w.panel.pending.voice == "v3"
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


class TestEnvelopePropagation:
    """The ribbon shows a short history of the sound, not one number:
    intensity changes are born at the centre and sweep outward."""

    def test_widget_feeds_its_history_and_sweeps(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_intensity(0.0)
        for _ in range(60):                 # a second of quiet
            b._advance(1 / 30)
        b.set_intensity(1.0)
        b._advance(1 / 30)
        b._advance(1 / 30)                  # centre already rising, tips not
        prof = b._env.profile(b._anim_t)
        mid = len(prof) // 2
        assert prof[mid] > prof[mid + 30] >= prof[-1]

    def test_rendered_ribbon_grows_from_the_centre_outward(self, app):
        """50 ms after a jump to full intensity the centre band is already
        loud while the outer band has not caught up yet (the per-point lag).
        The voice-driven extent is pinned to 1 so this isolates the lag."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 0.0
        for _ in range(90):               # 3 s of quiet, deterministic phase
            b._advance(1 / 30)
        b._target_intensity = 1.0         # jump: attack carries the centre up
        for _ in range(2):
            b._advance(1 / 30)
        pin_reach(b, 1.0)             # isolate amplitude, not reach
        early = b.grab().toImage()
        for _ in range(30):               # a second on: the lag window has passed
            b._advance(1 / 30)
        pin_reach(b, 1.0)
        late = b.grab().toImage()
        b.close()

        def ribbon_pixels(img):
            """Solid-ribbon pixels per column, central rows only (the outer
            ring stroke never enters this row/column window)."""
            arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
                img.height(), img.width(), 4).astype(int)
            solid = (arr[..., :3].sum(axis=2) > 300) & (arr[..., 3] > 200)
            return solid[60:140, :].sum(axis=0)

        early_px, late_px = ribbon_pixels(early), ribbon_pixels(late)
        growth = late_px - early_px
        d = 200
        inner = int(growth[d // 2 - 30:d // 2 + 30].sum())       # |x-c| < 0.15 d
        outer = int(growth[d // 2 - 58:d // 2 - 30].sum()) + \
            int(growth[d // 2 + 30:d // 2 + 58].sum())           # 0.15..0.29 d
        assert outer > inner          # the outer band grows the most: it lagged


class TestAudioExtent:
    """In speaking the wave grows out of the centre point with the voice
    and retracts into it during silence; other modes are untouched."""

    def settle(self, b, seconds, dt=1 / 30):
        for _ in range(int(seconds / dt)):
            b._advance(dt)

    def test_silence_retracts_to_the_point(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(0.0)
        self.settle(b, 2.0)
        assert b._audio_extent < 0.05

    def test_voice_extends_the_wave(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        assert b._audio_extent > 0.9

    def test_the_reach_eases_instead_of_jumping(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(0.0)
        self.settle(b, 2.0)
        b.set_intensity(1.0)
        b._advance(1 / 30)
        assert 0.0 < b._audio_extent < 1.0

    def test_low_voice_still_reaches_full_length(self, app):
        """A quiet input must not get stuck mid-transition: loudness shapes
        the amplitude, not the reach."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(0.2)                # quiet but real voice
        self.settle(b, 1.5)
        assert b._audio_extent > 0.9

    def test_short_pause_keeps_the_line(self, app):
        """A pause inside the turn only flattens the wave; the reach holds."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        assert b._audio_extent > 0.9
        b.set_intensity(0.0)
        self.settle(b, 0.5)                 # shorter than TURN_SILENCE_SECONDS
        assert b._audio_extent > 0.9        # the line stays
        assert b._intensity < 0.1           # but the wave has flattened
        b.close()

    def test_long_silence_ends_the_turn(self, app):
        """Only a long silence contracts the line back to the point."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        b.set_intensity(0.0)
        self.settle(b, TURN_SILENCE_SECONDS + 0.5)
        assert b._audio_extent == 0.0       # linear slew: arrives, no trailing
        b.close()

    def test_voice_resumes_without_retracting(self, app):
        """A pause followed by voice never drops the reach mid-turn."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        b.set_intensity(0.0)
        self.settle(b, 0.5)                 # a pause inside the turn
        b.set_intensity(1.0)
        self.settle(b, 0.2)
        assert b._audio_extent > 0.9        # never contracted in between
        b.close()

    def test_retract_is_linear_not_exponential(self, app):
        """One tick from full retracts by exactly rate*dt — a constant
        slew, so the last sliver of line does not linger asymptotically."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        b.set_intensity(0.0)
        b._extent_level = 0.0               # target drops at once
        b._turn_active = False              # end of turn: the latch releases
        before = b._audio_extent
        b._advance(1 / 30)
        assert before - b._audio_extent == pytest.approx(4.0 / 30, abs=0.02)
        b.close()

    def test_other_modes_keep_the_faders_reach(self, app):
        for mode in (VisualMode.LISTENING, VisualMode.IDLE):
            b = RibbonBubbleWidget(UiSettings(size=200))
            b.set_mode(mode)
            b.set_intensity(0.0)
            self.settle(b, 1.0)
            assert b._audio_extent == pytest.approx(1.0)

    def test_retract_weight_rises_while_the_extent_falls(self, app):
        """The body's drop profile follows the extent direction: expand
        profile while the line grows/holds, retract profile while it
        shrinks (the circle re-forms only when the line is close)."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        assert b._retract_w < 0.1               # grew and holds: expand profile
        b.set_intensity(0.0)
        b._extent_level = 0.0                   # target drops at once
        b._turn_active = False                  # end of turn: the latch releases
        ws = []
        for _ in range(6):
            b._advance(1 / 30)
            ws.append(b._retract_w)
        assert all(y > x for x, y in zip(ws, ws[1:]))   # rises while falling
        assert ws[-1] > 0.5
        b.close()

    def test_rendered_silence_is_the_dot_voice_is_the_wave(self, app):
        def bright_columns(img):
            arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
                img.height(), img.width(), 4).astype(int)
            solid = (arr[..., :3].sum(axis=2) > 300) & (arr[..., 3] > 200)
            return solid[60:140, :].sum(axis=0)

        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b.set_intensity(0.0)
        self.settle(b, 2.0)
        silent = bright_columns(b.grab().toImage())
        b.set_intensity(1.0)
        self.settle(b, 1.5)
        loud = bright_columns(b.grab().toImage())
        b.close()
        d = 200
        outer = slice(d // 2 + 40, d // 2 + 80)      # away from centre and border
        assert silent[outer].sum() == 0              # no wave out there in silence
        assert loud[outer].sum() > 20                # the wave reaches out
        assert silent[d // 2 - 5:d // 2 + 5].sum() > 0   # the centre dot is lit


class TestDotVolume:
    """The centre dot shrinks in size (not alpha) as the wave extends."""

    def above_centre_lit(self, b):
        """Lit pixels in the band just above the centre.  The silent line
        is flat (amplitude floor ~1 px) and never reaches here — only the
        dot's upper half does, so this measures the dot's size alone."""
        img = b.grab().toImage()
        img = img.convertToFormat(img.Format.Format_RGBA8888)
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
            img.height(), img.width(), 4).astype(int)
        band = arr[90:98, 88:112]
        return int(((band[..., :3].sum(axis=2) > 300) & (band[..., 3] > 200)).sum())

    def lit_span(self, b):
        """Horizontal span of lit pixels around the centre row: the lens
        and the line share the reach, so this tracks the tails leading."""
        img = b.grab().toImage()
        img = img.convertToFormat(img.Format.Format_RGBA8888)
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
            img.height(), img.width(), 4).astype(int)
        band = arr[94:107, 20:180]      # central columns: the border ring
        lit = (band[..., :3].sum(axis=2) > 300) & (band[..., 3] > 200)  # stays out
        cols = np.where(lit.any(axis=0))[0]
        return int(cols[-1] - cols[0]) if len(cols) else 0

    def test_the_lens_leads_with_its_tails_and_merges_at_full_reach(self, app):
        """Reference behaviour: circle at rest; the pointed tails shoot out
        early (span grows fast) while the bulge holds (math-level curve);
        at full reach the lens has collapsed into the line's thickness."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 0.0
        for _ in range(60):
            b._advance(1 / 30)          # settle silent: full dot
        pin_reach(b, 0.0)
        rest_above = self.above_centre_lit(b)     # circle top visible
        rest_span = self.lit_span(b)
        pin_reach(b, 0.3)
        early_span = self.lit_span(b)
        pin_reach(b, 1.0)
        late_above = self.above_centre_lit(b)     # merged: lens thinner than the line
        b.close()
        assert rest_above >= 8                      # full circle at rest
        assert rest_span <= 14                      # just the dot (10 px + AA)
        assert early_span > 3 * rest_span           # tails lead the extension
        assert late_above <= 2                      # bulge gone into the line

    def test_the_dot_keeps_its_brightness_while_shrinking(self, app):
        """A shape change, not a fade: the remaining dot pixels stay lit."""
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 0.0
        for _ in range(60):
            b._advance(1 / 30)
        pin_reach(b, 0.0)
        full = b.grab().toImage()
        full = full.convertToFormat(full.Format.Format_RGBA8888)
        pin_reach(b, 0.8)           # mid-drain: smaller drop, same ink
        half = b.grab().toImage()
        half = half.convertToFormat(half.Format.Format_RGBA8888)
        b.close()

        def peak(img):
            arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
                img.height(), img.width(), 4).astype(int)
            box = arr[88:112, 88:112]
            return int(box[..., :3].sum(axis=2).max())

        assert peak(half) >= peak(full) * 0.9     # same colour, smaller size


class TestLineNoFade:
    """The line keeps its ink while retracting: shape change, not fade."""

    def peak_over_phases(self, b, ext, n=10):
        """Brightest pixel sum in the central band, maxed over n phases
        (antialiasing coverage varies with subpixel position, so sample
        several).  The reach is re-pinned after every advance."""
        peak = 0
        for _ in range(n):
            pin_reach(b, ext)
            img = b.grab().toImage()
            img = img.convertToFormat(img.Format.Format_RGBA8888)
            arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
                img.height(), img.width(), 4).astype(int)
            peak = max(peak, int(arr[60:140, 20:180, :3].sum(axis=2).max()))
            b._advance(1 / 30)
        return peak

    def test_retracting_line_keeps_its_brightness(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 0.8
        for _ in range(45):
            b._advance(1 / 30)          # settled, full wave
        full = self.peak_over_phases(b, 0.8)
        small = self.peak_over_phases(b, 0.3)
        b.close()
        assert small >= full * 0.9      # same ink, less line


class TestLineLensSeam:
    """Where the line crosses the circle body the pixels must be identical:
    one opaque ink, glow under the lens, core over it."""

    def test_no_seam_where_the_line_crosses_the_circle(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 0.0
        for _ in range(60):
            b._advance(1 / 30)              # settle silent
        pin_reach(b, 0.03)             # retract end-state: circle + stub
        img = b.grab().toImage()
        img = img.convertToFormat(img.Format.Format_RGBA8888)
        b.close()
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
            img.height(), img.width(), 4).astype(int)
        disk = arr[98:103, 98:103, :3].sum(axis=2)   # 5x5 inside the circle
        # the core stroke crosses this disk horizontally; before the fix its
        # pixels were brighter than the lens body.  Now: one uniform ink.
        assert disk.max() - disk.min() < 25
        centre_row = disk[2, :].mean()      # the row the line crosses
        off_rows = (disk[0, :].mean() + disk[4, :].mean()) / 2
        assert abs(centre_row - off_rows) < 12


class TestLensRidesLine:
    """One body, one wave: the drop is part of the same outline as the
    stream, so no column shows two separate lit bands (before, the lens
    drew its own smaller wave — two lines)."""

    def test_no_second_wave_while_the_drop_is_out(self, app):
        b = RibbonBubbleWidget(UiSettings(size=200))
        b.show()
        b.set_mode(VisualMode.SPEAKING)
        b._target_intensity = b._intensity = 1.0
        for _ in range(45):
            b._advance(1 / 30)          # settled loud: a full sine
        pin_reach(b, 0.65)              # mid-drain: drop visible on the stream
        img = b.grab().toImage()
        img = img.convertToFormat(img.Format.Format_RGBA8888)
        b.close()
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(
            img.height(), img.width(), 4).astype(int)
        bright = (arr[..., :3].sum(axis=2) > 300) & (arr[..., 3] > 200)
        for x in range(60, 141, 4):     # central columns, inside the lens
            rows = np.where(bright[40:160, x])[0]
            if len(rows) < 2:
                continue
            assert (np.diff(rows) <= 2).all(), f"column {x}: two lit bands"
