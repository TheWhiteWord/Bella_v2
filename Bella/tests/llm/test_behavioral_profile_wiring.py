"""Offline tests for the evaluation-side profile wiring (PH4TSK2).

behavioral.py renders Jev-stage replies with the ACTIVE PROFILE's
TTS model/voice (None keeps the .env default), validates the profile
voice at run start when the Jev stage is selected (before any
generation), and records the active profile name in replies.json.
All endpoint surfaces (generation, TTS POST, validate_tts) are
mocked — offline only. A full run() still raises on primary probes
(the PH5 gate, by design); these tests assert the profile wiring
happens before that raise and that replies.json is already written.
"""
import io
import json
import sys
import wave
from pathlib import Path

import pytest
import yaml

# behavioral.py inserts these two paths itself at import time; repeat
# them here so a plain `import behavioral` works under pytest collection.
REPO_ROOT = Path(__file__).resolve().parents[3]
for _path in (REPO_ROOT / "Bella", REPO_ROOT / "evaluation" / "llm"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import behavioral  # noqa: E402

from src.llm.profile_manager import ProfileConfig  # noqa: E402


def _make_wav(rate=16000, samples=160):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x01\x00" * samples)
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


class _FakeTTSClient:
    """httpx stand-in that records TTS payloads and returns a WAV."""

    def __init__(self):
        self.payloads = []

    async def post(self, url, json=None):
        self.payloads.append(json)
        return _FakeResponse(_make_wav())


def _profile_with_tts(tmp_path, tts):
    pdir = tmp_path / "profiles"
    pdir.mkdir(exist_ok=True)
    (pdir / "p.yaml").write_text(
        yaml.safe_dump({"name": "wiring-test", "active": True, "tts": tts}),
        encoding="utf-8")
    return ProfileConfig(profiles_dir=str(pdir))


# -- TTS render payload ---------------------------------------------------

@pytest.mark.asyncio
async def test_tts_render_payload_honors_profile_overrides(tmp_path):
    profile = _profile_with_tts(
        tmp_path, {"model": "custom_tts", "voice": "alba"})
    client = _FakeTTSClient()
    samples = await behavioral._tts_render(client, "Hello there.", profile)
    assert len(samples) == 160  # int16 samples from the rendered WAV
    (payload,) = client.payloads
    assert payload["model"] == "custom_tts"
    assert payload["voice"] == "alba"
    assert payload["input"] == "Hello there."
    assert payload["response_format"] == "wav"


@pytest.mark.asyncio
async def test_tts_render_payload_keeps_env_when_profile_null(
        tmp_path, monkeypatch):
    monkeypatch.setenv("BELLA_TTS_MODEL", "env_tts")
    monkeypatch.setenv("BELLA_TTS_VOICE", "env_voice")
    profile = _profile_with_tts(tmp_path, {"model": None, "voice": None})
    client = _FakeTTSClient()
    await behavioral._tts_render(client, "Hi.", profile)
    (payload,) = client.payloads
    assert payload["model"] == "env_tts"
    assert payload["voice"] == "env_voice"


@pytest.mark.asyncio
async def test_tts_render_partial_override_keeps_other_env_default(
        tmp_path, monkeypatch):
    # voice overridden, model left null -> the .env model stays
    monkeypatch.setenv("BELLA_TTS_MODEL", "env_tts")
    profile = _profile_with_tts(tmp_path, {"model": None, "voice": "alba"})
    client = _FakeTTSClient()
    await behavioral._tts_render(client, "Hi.", profile)
    (payload,) = client.payloads
    assert payload["model"] == "env_tts"
    assert payload["voice"] == "alba"


# -- run() wiring: validate_tts condition + profile name ------------------

class _RunArgs:
    samples = 1
    first_stage = "none"
    llm_assessor = "self"


def _mock_run_environment(tmp_path, monkeypatch, first_stage):
    """Mock generation + results dir; patch validate_tts with a
    recorder that notes how many generations happened so far. A full
    run() then raises the PH5 primary-probe error at review build
    (by design) — after replies.json is written."""
    generations = []

    async def fake_generation(client, model, persona, turn_messages, params):
        generations.append(1)
        return ("A scripted reply.", 0.42)

    monkeypatch.setattr(behavioral, "one_generation", fake_generation)
    results = tmp_path / "results" / "behavioral"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)

    validate_seen = []

    async def fake_validate_tts(self):
        validate_seen.append(len(generations))

    monkeypatch.setattr(ProfileConfig, "validate_tts", fake_validate_tts)

    args = _RunArgs()
    args.first_stage = first_stage
    return args, validate_seen, results, generations


@pytest.mark.asyncio
async def test_run_validates_profile_tts_before_generation_when_jev_stage(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "jev")
    # primary probes raise until PH5 — the wiring runs before that
    with pytest.raises(RuntimeError) as excinfo:
        await behavioral.run("Qwen3_8B", args)
    assert "PH5" in str(excinfo.value)
    assert generations  # generation happened (then the sheet build raised)
    assert validate_seen == [0]  # validated BEFORE any generation


@pytest.mark.asyncio
async def test_run_does_not_validate_tts_without_jev_stage(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "llm")
    with pytest.raises(RuntimeError):
        await behavioral.run("Qwen3_8B", args)
    assert validate_seen == []  # no TTS render planned -> no validation


@pytest.mark.asyncio
async def test_run_records_active_profile_name_in_replies(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "none")
    with pytest.raises(RuntimeError):
        await behavioral.run("Qwen3_8B", args)
    doc = json.loads((results / "Qwen3_8B" / "replies.json").read_text())
    assert doc["model"] == "Qwen3_8B"
    assert doc["profile"] == "bella"  # the shipped active profile
    n_tests = len(behavioral.load_cases()["tests"])
    assert len(doc["runs"]) == n_tests  # 1 sample each, mocked replies
    assert doc["runs"][0]["reply"] == "A scripted reply."
