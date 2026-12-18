import subprocess

import audio_monitor

SOURCES = ("1\talsa_input.mic\tmodule\ts16le\tRUNNING\n"
           "2\talsa_output.usb.analog-stereo.monitor\tmodule\ts16le\tIDLE\n"
           "3\talsa_output.pci.analog-stereo.monitor\tmodule\ts16le\tIDLE\n")


def fake_pactl(sources=SOURCES, default="alsa_output.pci.analog-stereo"):
    def run(*args):
        return default + "\n" if args[0] == "get-default-sink" else sources
    return run


def quiet(_msg):
    pass


def test_explicit_monitor_wins(monkeypatch):
    monkeypatch.setenv("BELLA_MONITOR_SOURCE", "my.monitor")
    assert audio_monitor.detect_monitor_source(quiet) == "my.monitor"


def test_auto_means_detect(monkeypatch):
    monkeypatch.setenv("BELLA_MONITOR_SOURCE", "auto")
    monkeypatch.delenv("BELLA_SINK", raising=False)
    monkeypatch.setattr(audio_monitor, "_pactl", fake_pactl())
    assert audio_monitor.detect_monitor_source(quiet) == "alsa_output.pci.analog-stereo.monitor"


def test_bella_sink_selects_its_monitor(monkeypatch):
    monkeypatch.delenv("BELLA_MONITOR_SOURCE", raising=False)
    monkeypatch.setenv("BELLA_SINK", "alsa_output.usb.analog-stereo")
    monkeypatch.setattr(audio_monitor, "_pactl", fake_pactl())
    assert audio_monitor.detect_monitor_source(quiet) == "alsa_output.usb.analog-stereo.monitor"


def test_falls_back_to_first_monitor(monkeypatch):
    monkeypatch.delenv("BELLA_MONITOR_SOURCE", raising=False)
    monkeypatch.setenv("BELLA_SINK", "unknown_sink")
    monkeypatch.setattr(audio_monitor, "_pactl", fake_pactl())
    assert audio_monitor.detect_monitor_source(quiet) == "alsa_output.usb.analog-stereo.monitor"


def test_no_monitors_returns_none(monkeypatch):
    monkeypatch.delenv("BELLA_MONITOR_SOURCE", raising=False)
    monkeypatch.delenv("BELLA_SINK", raising=False)
    monkeypatch.setattr(audio_monitor, "_pactl", fake_pactl(sources="1\tmic\tm\tf\tR\n"))
    assert audio_monitor.detect_monitor_source(quiet) is None


def test_pactl_failures_return_none(monkeypatch):
    monkeypatch.delenv("BELLA_MONITOR_SOURCE", raising=False)

    def missing(*a):
        raise FileNotFoundError("pactl")

    def failing(*a):
        raise subprocess.CalledProcessError(1, "pactl")
    for boom in (missing, failing):
        monkeypatch.setattr(audio_monitor, "_pactl", boom)
        assert audio_monitor.detect_monitor_source(quiet) is None
