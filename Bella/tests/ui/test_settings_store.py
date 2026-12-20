import os

import pytest

import settings_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_store, "SETTINGS", tmp_path / "settings.json")
    for key in settings_store.ENV.values():
        monkeypatch.delenv(key, raising=False)
    return settings_store


def test_save_and_load_round_trip(store):
    store.save_settings({"voice": "clara", "chat_model": "m1", "bogus": "x"})
    assert store.load_settings() == {"voice": "clara", "chat_model": "m1"}


def test_apply_picks_merges_and_persists(store):
    store.save_settings({"voice": "bella", "chat_model": "m1"})
    merged = store.apply_picks({"voice": "clara"})
    assert merged == {"voice": "clara", "chat_model": "m1"}
    assert store.load_settings() == {"voice": "clara", "chat_model": "m1"}


def test_apply_picks_empty_keeps_settings(store):
    store.save_settings({"voice": "bella"})
    assert store.apply_picks({}) == {"voice": "bella"}
    assert store.load_settings() == {"voice": "bella"}


def test_apply_to_env_exports(store):
    store.save_settings({"voice": "clara", "chat_model": "m1", "persona": "bella"})
    settings = store.apply_to_env()
    assert settings["voice"] == "clara"
    assert os.environ["BELLA_TTS_VOICE"] == "clara"
    assert os.environ["BELLA_CHAT_MODEL"] == "m1"
    assert os.environ["BELLA_PROFILE"] == "bella"


def test_missing_settings_is_empty(store):
    assert store.load_settings() == {}
    assert store.apply_to_env() == {}