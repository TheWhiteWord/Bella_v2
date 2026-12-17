"""Offline tests for the evaluation-side profile wiring (PH4TSK2,
unwrapped in PH5TSK2).

behavioral.py renders Jev-stage replies with the ACTIVE PROFILE's
TTS model/voice (None keeps the .env default), validates the profile
voice at run start when the Jev stage is selected (before any
generation), and records the active profile name in replies.json.
All endpoint surfaces (generation, TTS POST, validate_tts, question
ensure) are mocked — offline only. Since PH5TSK2 primary probes
resolve from a (mocked) question store, run() completes: these tests
assert full runs — replies.json + review.md written, validate_tts
called before any generation, question sets ensured before any
generation.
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


def _fixture_items(category, n=3):
    return [{"question_id": f"{category}-{i}",
             "category": category, "behavior": f"behavior {i}",
             "question": f"Does the reply show behavior number {i} "
                         f"of the {category} category clearly?",
             "type": "binary", "context": "none",
             "polarity": "yes_good", "hard": i == 2}
            for i in range(1, n + 1)]


def _mock_run_environment(tmp_path, monkeypatch, first_stage):
    """Mock generation, the results dir, and the question-set
    ensure/resolve path (PH5: primary probes resolve from a store --
    here a fixture), and patch validate_tts with a recorder that
    notes how many generations happened so far. A full run() then
    completes: replies.json + review.md written, all primary probes
    rendered as per-item questions."""
    generations = []

    async def fake_generation(client, model, persona, turn_messages, params):
        generations.append(1)
        return ("A scripted reply.", 0.42)

    monkeypatch.setattr(behavioral, "one_generation", fake_generation)
    results = tmp_path / "results" / "behavioral"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)

    # PH5: a bypassing ensure + fixture question sets (the store is
    # exercised end-to-end in test_question_integration.py)
    async def fake_ensure(primary_composed, client, args):
        return {c: {"status": "bypass", "input_hash": "fixture",
                    "n_items": 3}
                for c in primary_composed}

    monkeypatch.setattr(behavioral, "ensure_question_sets", fake_ensure)

    def fake_resolve(categories, texts_by_category, args=None):
        return {c: _fixture_items(c) for c in categories}

    monkeypatch.setattr(behavioral, "resolve_question_sets", fake_resolve)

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
    # the Jev stage itself is endpoint-bound; record it was reached
    # (after generation) rather than calling the real thing
    jev_calls = []

    async def fake_jev(*a, **kw):
        jev_calls.append(len(generations))

    monkeypatch.setattr(behavioral, "_jev_evaluate", fake_jev)
    summary = await behavioral.run("Qwen3_8B", args)
    assert summary["generations"] > 0        # the run completed
    assert jev_calls == [len(generations)]   # jev stage reached, after gen
    assert validate_seen == [0]  # validated BEFORE any generation
    assert (results / "Qwen3_8B" / "review.md").exists()


@pytest.mark.asyncio
async def test_run_does_not_validate_tts_without_jev_stage(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "llm")
    # the llm stage-1 is endpoint-bound; record it was reached
    llm_calls = []

    async def fake_llm(*a, **kw):
        llm_calls.append(1)

    monkeypatch.setattr(behavioral, "_llm_verdicts", fake_llm)
    summary = await behavioral.run("Qwen3_8B", args)
    assert summary["generations"] > 0        # the run completed
    assert llm_calls == [1]                  # llm stage reached, no TTS
    assert validate_seen == []  # no TTS render planned -> no validation


@pytest.mark.asyncio
async def test_run_records_active_profile_name_in_replies(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "none")
    summary = await behavioral.run("Qwen3_8B", args)
    assert summary["generations"] > 0
    doc = json.loads((results / "Qwen3_8B" / "replies.json").read_text())
    assert doc["model"] == "Qwen3_8B"
    assert doc["profile"] == "bella"  # the shipped active profile
    # PH5: question-set provenance in the run header
    assert doc["questions"]["builder_model"] == behavioral.builder_model_id()
    identity = doc["questions"]["categories"]["identity"]
    assert identity["status"] == "bypass"
    assert len(identity["items"]) == 3
    n_tests = len(behavioral.load_cases()["tests"])
    assert len(doc["runs"]) == n_tests  # 1 sample each, mocked replies
    assert doc["runs"][0]["reply"] == "A scripted reply."
    # the review sheet renders primary probes per item (category#id)
    review = (results / "Qwen3_8B" / "review.md").read_text()
    assert "- [identity#identity-1] " in review
    assert "thinly covered" not in review  # all primaries resolved
