"""Unit tests for src/utility/tracer.py (trace event recording)."""
import json
import os

import pytest

from src.utility import tracer as tracer_module
from src.utility.tracer import Tracer


@pytest.fixture()
def tr(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TRACE", "1")
    instance = Tracer(path=str(tmp_path / "trace.jsonl"))
    return instance


def test_event_writes_jsonl(tr):
    tr.reset()
    tr.event("state", state="LISTENING")
    tr.timed("chat", started=0.0, model="m")
    # two records with the expected fields
    lines = open(tr.path).read().strip().split("\n")
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["kind"] == "state"
    assert first["state"] == "LISTENING"
    assert "t" in first
    second = json.loads(lines[1])
    assert second["kind"] == "chat"
    assert second["model"] == "m"
    assert isinstance(second["ms"], int)


def test_reset_truncates(tr):
    tr.reset()
    tr.event("state", state="A")
    tr.reset()
    assert open(tr.path).read() == ""


def test_disabled_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TRACE", "0")
    instance = Tracer(path=str(tmp_path / "trace.jsonl"))
    instance.reset()
    instance.event("state", state="X")
    assert not os.path.exists(instance.path)


def test_unwritable_path_is_silently_ignored(tmp_path):
    instance = Tracer(path=str(tmp_path / "no-such-dir" / "trace.jsonl"))
    instance.enabled = True
    instance.event("state", state="X")  # must not raise
    assert not os.path.exists(instance.path)


def test_module_singleton_exists():
    assert isinstance(tracer_module.tracer, Tracer)
