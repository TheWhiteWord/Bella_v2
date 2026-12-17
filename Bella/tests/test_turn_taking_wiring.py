"""Tests for turn-taking wiring in main.py (BELLA_EOU).

The recorder-side policy is covered by tests/utility/test_eou_recorder.py
and the decider by tests/utility/test_turn_end_decider.py; these pin
the WIRING: a decider is attached iff the flag is ON, and the Jev
warmup is requested iff either turn-taking flag is ON.
"""
import pytest

import main as main_module
from src.utility.buffered_recorder import BufferedRecorder
from src.utility.turn_end_decider import JevTurnEndDecider


class TestAttachTurnTaking:
    def test_attaches_decider_when_eou_on(self, monkeypatch):
        monkeypatch.setenv("BELLA_EOU", "1")
        recorder = BufferedRecorder()
        main_module.attach_turn_taking(recorder)
        assert isinstance(recorder.turn_end_decider, JevTurnEndDecider)

    def test_attaches_nothing_when_eou_off(self, monkeypatch):
        monkeypatch.setenv("BELLA_EOU", "0")
        recorder = BufferedRecorder()
        main_module.attach_turn_taking(recorder)
        assert recorder.turn_end_decider is None

    def test_attaches_decider_when_eou_unset(self, monkeypatch):
        # EOU defaults ON: unset means enabled
        monkeypatch.delenv("BELLA_EOU", raising=False)
        recorder = BufferedRecorder()
        main_module.attach_turn_taking(recorder)
        assert isinstance(recorder.turn_end_decider, JevTurnEndDecider)


class TestJevWarmupNeeded:
    def test_on_when_both_flags_unset(self, monkeypatch):
        # both default ON: unset means warmup needed
        monkeypatch.delenv("BELLA_EOU", raising=False)
        monkeypatch.delenv("BELLA_BARGE_IN", raising=False)
        assert main_module.jev_warmup_needed() is True

    def test_on_when_eou_only(self, monkeypatch):
        monkeypatch.setenv("BELLA_EOU", "1")
        monkeypatch.delenv("BELLA_BARGE_IN", raising=False)
        assert main_module.jev_warmup_needed() is True

    def test_on_when_barge_in_only(self, monkeypatch):
        monkeypatch.delenv("BELLA_EOU", raising=False)
        monkeypatch.setenv("BELLA_BARGE_IN", "1")
        assert main_module.jev_warmup_needed() is True

    def test_off_when_both_flags_falsy(self, monkeypatch):
        monkeypatch.setenv("BELLA_EOU", "off")
        monkeypatch.setenv("BELLA_BARGE_IN", "0")
        assert main_module.jev_warmup_needed() is False
