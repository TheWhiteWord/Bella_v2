import json
import os

import pytest

import pending_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(pending_store, "PENDING", tmp_path / "pending.json")
    monkeypatch.setattr(pending_store, "SETTINGS", tmp_path / "settings.json")
    for key in pending_store.ENV.values():
        monkeypatch.delenv(key, raising=False)
    return pending_store


def test_apply_merges_pending_into_settings_and_exports(store):
    store.SETTINGS.write_text('{"voice": "bella", "chat_model": "m1"}')
    store.save_pending({"voice": "clara"})
    merged = store.apply_saved()
    assert merged == {"voice": "clara", "chat_model": "m1"}
    assert json.loads(store.SETTINGS.read_text()) == {"voice": "clara", "chat_model": "m1"}
    assert not store.PENDING.exists()
    assert os.environ["BELLA_TTS_VOICE"] == "clara"
    assert os.environ["BELLA_CHAT_MODEL"] == "m1"


def test_apply_without_pending_keeps_settings_and_exports(store):
    store.SETTINGS.write_text('{"voice": "bella"}')
    merged = store.apply_saved()
    assert merged == {"voice": "bella"}
    assert json.loads(store.SETTINGS.read_text()) == {"voice": "bella"}
    assert os.environ["BELLA_TTS_VOICE"] == "bella"


def test_save_pending_empty_removes_file(store):
    store.save_pending({"voice": "clara"})
    assert store.PENDING.exists()
    store.save_pending({})
    assert not store.PENDING.exists()


def test_corrupt_files_are_ignored(store):
    store.SETTINGS.write_text("not json")
    store.PENDING.write_text("[]")
    assert store.apply_saved() == {}