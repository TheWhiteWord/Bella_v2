"""Tests for the profile TTS plumbing (PH2TSK2).

ProfileConfig.validate_tts() checks the active profile's TTS voice
against the endpoint's voice list (GET /v1/audio/voices via inference
config), and main.py passes the profile's model/voice to RemoteTTS
(None keeps the .env default) plus calls validate_tts() eagerly during
validate_endpoints. list_voices / list_models / RemoteTTS are mocked —
these tests are offline (no endpoint required).
"""
import pytest
import yaml

import main as main_module
from src.inference import config as endpoint_config
from src.llm.profile_manager import ProfileConfig, ProfileConfigError


def write_profile(tmp_path, data):
    """One active profile in a temp dir; returns the dir path."""
    pdir = tmp_path / "profiles"
    pdir.mkdir(exist_ok=True)
    (pdir / "p.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return str(pdir)


def profile_with_tts(tmp_path, tts):
    return ProfileConfig(profiles_dir=write_profile(
        tmp_path, {"name": "tts-test", "active": True, "tts": tts}
    ))


def mock_list_voices(monkeypatch, voices, calls):
    """Replace inference config's list_voices with a recording fake."""
    async def fake_list_voices(tts_model_id, service=None):
        calls.append((tts_model_id, service))
        return voices
    monkeypatch.setattr(endpoint_config, "list_voices", fake_list_voices)


# -- ProfileConfig.validate_tts -----------------------------------------

@pytest.mark.asyncio
async def test_validate_tts_ok_when_voice_present(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TTS_MODEL", "env_tts")
    calls = []
    mock_list_voices(monkeypatch, ["alba", "bob"], calls)
    profile = profile_with_tts(tmp_path, {"model": None, "voice": "alba"})
    await profile.validate_tts()  # no raise
    # target model falls back to the .env default
    assert calls == [("env_tts", "tts")]


@pytest.mark.asyncio
async def test_validate_tts_absent_voice_raises_listing_voices(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TTS_MODEL", "env_tts")
    mock_list_voices(monkeypatch, ["alba", "bob"], [])
    profile = profile_with_tts(tmp_path, {"model": None, "voice": "zoe"})
    with pytest.raises(ProfileConfigError) as excinfo:
        await profile.validate_tts()
    message = str(excinfo.value)
    # same message shape as RemoteTTS's voice error
    assert "Voice 'zoe' is not available for model 'env_tts'" in message
    assert "['alba', 'bob']" in message


@pytest.mark.asyncio
async def test_validate_tts_noop_when_both_fields_null(monkeypatch):
    calls = []
    mock_list_voices(monkeypatch, ["alba"], calls)
    profile = ProfileConfig()  # shipped default: tts model/voice null
    await profile.validate_tts()
    assert calls == []  # no endpoint call made


@pytest.mark.asyncio
async def test_validate_tts_model_override_changes_queried_model(tmp_path, monkeypatch):
    calls = []
    mock_list_voices(monkeypatch, ["alba"], calls)
    profile = profile_with_tts(tmp_path, {"model": "custom_tts", "voice": "alba"})
    await profile.validate_tts()
    assert calls == [("custom_tts", "tts")]


@pytest.mark.asyncio
async def test_validate_tts_model_only_makes_no_call(tmp_path, monkeypatch):
    calls = []
    mock_list_voices(monkeypatch, ["alba"], calls)
    profile = profile_with_tts(tmp_path, {"model": "custom_tts", "voice": None})
    await profile.validate_tts()  # a model alone has nothing to validate
    assert calls == []


@pytest.mark.asyncio
async def test_validate_tts_tolerates_endpoint_without_voices_route(tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TTS_MODEL", "env_tts")
    calls = []
    mock_list_voices(monkeypatch, [], calls)  # route missing -> empty list
    profile = profile_with_tts(tmp_path, {"model": None, "voice": "zoe"})
    await profile.validate_tts()  # mirrors RemoteTTS.check(): nicety, no raise
    assert calls == [("env_tts", "tts")]


# -- main.py wiring -------------------------------------------------------

def mock_remote_tts(monkeypatch):
    """Replace main.RemoteTTS with a constructor-recording fake."""
    recorded = {}

    class FakeRemoteTTS:
        def __init__(self, sink_name=None, **kwargs):
            recorded["sink_name"] = sink_name
            recorded["kwargs"] = kwargs
            self.model = kwargs.get("model", "env-model")
            self.voice = kwargs.get("voice", "env-voice")

    monkeypatch.setattr(main_module, "RemoteTTS", FakeRemoteTTS)
    return recorded


@pytest.mark.asyncio
async def test_init_tts_engine_passes_profile_overrides(tmp_path, monkeypatch):
    recorded = mock_remote_tts(monkeypatch)
    profile = profile_with_tts(tmp_path, {"model": "custom_tts", "voice": "alba"})
    engine = await main_module.init_tts_engine(sink_name="sink1", profile=profile)
    assert recorded["sink_name"] == "sink1"
    assert recorded["kwargs"] == {"model": "custom_tts", "voice": "alba"}
    assert engine.model == "custom_tts"
    assert engine.voice == "alba"


@pytest.mark.asyncio
async def test_init_tts_engine_keeps_env_when_profile_fields_null(monkeypatch):
    recorded = mock_remote_tts(monkeypatch)
    engine = await main_module.init_tts_engine(profile=ProfileConfig())
    # no model/voice passed -> RemoteTTS falls back to .env
    assert recorded["kwargs"] == {}
    assert engine.model == "env-model"


@pytest.mark.asyncio
async def test_init_tts_engine_loads_active_profile_when_omitted(monkeypatch):
    recorded = mock_remote_tts(monkeypatch)
    engine = await main_module.init_tts_engine()
    # the shipped active profile leaves tts null -> .env defaults
    assert recorded["kwargs"] == {}


@pytest.mark.asyncio
async def test_validate_endpoints_calls_validate_tts_eagerly(monkeypatch):
    monkeypatch.setenv("BELLA_CHAT_MODEL", "chat-m")
    monkeypatch.setenv("BELLA_STT_MODEL", "stt-m")

    async def fake_list_models(service=None):
        return [{"id": "chat-m"}] if service == "chat" else [{"id": "stt-m"}]

    monkeypatch.setattr(endpoint_config, "list_models", fake_list_models)

    class FakeTTSEngine:
        model = "tts-m"
        voice = "v1"

        async def check(self):
            pass

        async def list_voices(self):
            return ["v1"]

    profile = ProfileConfig()
    called = []

    async def fake_validate_tts():
        called.append(True)

    monkeypatch.setattr(profile, "validate_tts", fake_validate_tts)
    await main_module.validate_endpoints("chat-m", FakeTTSEngine(), profile)
    assert called == [True]
