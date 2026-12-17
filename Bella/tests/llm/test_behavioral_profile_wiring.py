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
import json
import sys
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


def _profile_with_tts(tmp_path, tts):
    pdir = tmp_path / "profiles"
    pdir.mkdir(exist_ok=True)
    (pdir / "p.yaml").write_text(
        yaml.safe_dump({"name": "wiring-test", "active": True, "tts": tts}),
        encoding="utf-8")
    return ProfileConfig(profiles_dir=str(pdir))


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
    async def fake_ensure(primary_composed, client, args, kinds=None):
        return {c: {"status": "bypass", "input_hash": "fixture",
                    "n_items": 3}
                for c in primary_composed}

    monkeypatch.setattr(behavioral, "ensure_question_sets", fake_ensure)

    def fake_resolve(categories, texts_by_category, args=None, kinds=None):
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
async def test_run_reaches_the_kev_stage_after_generation(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "kev")
    # the Kev stage itself is endpoint-bound; record it was reached
    # (after generation) rather than calling the real thing
    kev_calls = []

    async def fake_kev(*a, **kw):
        kev_calls.append(len(generations))

    monkeypatch.setattr(behavioral, "_kev_evaluate", fake_kev)
    summary = await behavioral.run("Lexi_8B", args)
    assert summary["generations"] > 0        # the run completed
    assert kev_calls == [len(generations)]   # kev stage reached, after gen
    # the kev stage judges text: no TTS is ever rendered or validated
    assert validate_seen == []
    assert (results / "Lexi_8B" / "review.md").exists()


@pytest.mark.asyncio
async def test_run_does_not_validate_tts_without_kev_stage(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "llm")
    # the llm stage-1 is endpoint-bound; record it was reached
    llm_calls = []

    async def fake_llm(*a, **kw):
        llm_calls.append(1)

    monkeypatch.setattr(behavioral, "_llm_verdicts", fake_llm)
    summary = await behavioral.run("Lexi_8B", args)
    assert summary["generations"] > 0        # the run completed
    assert llm_calls == [1]                  # llm stage reached, no TTS
    assert validate_seen == []  # no TTS render planned -> no validation


@pytest.mark.asyncio
async def test_run_cycles_input_variants_across_samples(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "none")
    args.samples = 3
    summary = await behavioral.run("Lexi_8B", args)
    n_tests = len(behavioral.load_cases()["tests"])
    assert summary["generations"] == 3 * n_tests
    doc = json.loads((results / "Lexi_8B" / "replies.json").read_text())
    by_test = {}
    for run_ in doc["runs"]:
        by_test.setdefault(run_["test"], []).append(run_["input"])
    for test in behavioral.load_cases()["tests"]:
        # sample 0 the canonical input, samples 1-2 the variants —
        # each recorded per run in replies.json
        assert by_test[test["id"]] == [test["input"], *test["variants"]]


@pytest.mark.asyncio
async def test_run_records_active_profile_name_in_replies(
        tmp_path, monkeypatch):
    args, validate_seen, results, generations = _mock_run_environment(
        tmp_path, monkeypatch, "none")
    summary = await behavioral.run("Lexi_8B", args)
    assert summary["generations"] > 0
    doc = json.loads((results / "Lexi_8B" / "replies.json").read_text())
    assert doc["model"] == "Lexi_8B"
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
    review = (results / "Lexi_8B" / "review.md").read_text()
    assert "- [identity#identity-1] " in review
    assert "thinly covered" not in review  # all primaries resolved
