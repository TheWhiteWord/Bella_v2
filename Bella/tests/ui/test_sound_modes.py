"""SoundModeDecider: modes from the two sound channels alone."""
import pytest

from sound_modes import SoundModeDecider
from wave_math import VisualMode

# fast timings so tests stay short; thresholds left at defaults
FAST = dict(output_onset_s=0.1, output_hold_s=0.5, mic_hold_s=0.2)
LOUD = 0.5      # well above the on-thresholds
QUIET = 0.0     # well below the off-thresholds


def step(d, seconds, output=QUIET, mic=QUIET, loading=False, dt=0.03):
    """Run the decider for ``seconds`` and return the last mode."""
    mode = None
    t = 0.0
    while t < seconds:
        mode = d.update(dt, output, mic, loading=loading)
        t += dt
    return mode


def test_silence_is_idle():
    d = SoundModeDecider(**FAST)
    assert step(d, 1.0) is VisualMode.IDLE


def test_loud_output_becomes_speaking_after_the_onset():
    d = SoundModeDecider(**FAST)
    assert step(d, 0.05, output=LOUD) is VisualMode.IDLE   # onset not reached
    assert step(d, 0.10, output=LOUD) is VisualMode.SPEAKING


def test_short_blip_does_not_latch_speaking():
    d = SoundModeDecider(**FAST)
    step(d, 0.05, output=LOUD)          # shorter than the onset
    assert step(d, 1.0) is VisualMode.IDLE


def test_speaking_holds_through_short_pauses():
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    # a pause shorter than the hold: still speaking
    assert step(d, 0.3) is VisualMode.SPEAKING
    # sound returns: the hold timer restarts
    step(d, 0.2, output=LOUD)
    assert step(d, 0.3) is VisualMode.SPEAKING


def test_speaking_ends_after_the_hold():
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    assert step(d, 0.6) is VisualMode.IDLE   # longer than output_hold_s


def test_loud_mic_becomes_listening():
    d = SoundModeDecider(**FAST)
    assert step(d, 0.2, mic=LOUD) is VisualMode.LISTENING


def test_listening_releases_after_mic_silence():
    d = SoundModeDecider(**FAST)
    step(d, 0.2, mic=LOUD)
    assert step(d, 0.1, mic=QUIET) is VisualMode.LISTENING   # hold not reached
    assert step(d, 0.2, mic=QUIET) is VisualMode.IDLE


def test_output_wins_over_mic():
    """The mic hears her speakers: echo must not read as the user."""
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    assert step(d, 0.2, output=LOUD, mic=LOUD) is VisualMode.SPEAKING


def test_mic_latch_tracks_independently_during_speaking():
    """Both channels can be active at once: the mode gives the output
    priority, but the mic latch keeps tracking the user's channel so the
    theme can show its listening layer alongside her speaking layer."""
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    assert step(d, 0.2, output=LOUD, mic=LOUD) is VisualMode.SPEAKING
    assert d.output_active and d.mic_active
    # the user stops: the mic latch releases on its own hold while her
    # channel stays up
    step(d, 0.3, output=LOUD, mic=QUIET)
    assert d.output_active and not d.mic_active


def test_mic_takes_over_after_her_turn_ends():
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    step(d, 0.6)                        # her turn ends (hold expires)
    assert step(d, 0.1, mic=LOUD) is VisualMode.LISTENING


def test_loading_overrides_everything_and_resets():
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    assert step(d, 0.2, output=LOUD, mic=LOUD, loading=True) is VisualMode.LOADING
    # after loading, latches were reset: silence means idle, not speaking
    assert step(d, 0.1) is VisualMode.IDLE


def test_hysteresis_band_holds_timers():
    """Between off and on thresholds nothing accumulates either way."""
    d = SoundModeDecider(**FAST)
    step(d, 0.2, output=LOUD)
    band = (d.output_off + d.output_on) / 2.0
    assert step(d, 1.0, output=band) is VisualMode.SPEAKING   # hold frozen
