"""Offline tests for the category-probed behavioral harness (PH4TSK1).

behavioral_cases.yaml speaks CATEGORY ids (primary/secondary/
needs_history); behavioral.py resolves probes against the ACTIVE
PROFILE's composed categories. These tests pin: the authoritative
probe classification (PH4 phase file, decision 1) matches the cases
file exactly; the secondary question build (texts joined '; ',
trailing periods rstripped); the loud PH5 pointer for primary
probes; the case-load error for probed categories the active profile
does not compose; and profile variation (a preset dropped from a
category keeps it probed, a catalog without a probed persona
category errors loudly). The final smoke test exercises the
per-category rollup flows (collect/report) over synthetic stored
results — offline, no endpoint.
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

from src.llm.config_manager import PromptConfig  # noqa: E402
from src.llm.profile_manager import ProfileConfig  # noqa: E402

# The authoritative probe classification (PH4 phase file, decision 1):
# {test_id: {"primary": [...], "secondary": [...], "needs_history": [...]}}
CLASSIFICATION = {
    "casual_greeting": {
        "primary": ["identity"],
        "secondary": ["qualities", "energy", "length", "no_ai_preamble",
                     "spoken_form"],
        "needs_history": [],
    },
    "quick_preference": {
        "primary": ["qualities"],
        "secondary": ["length"],
        "needs_history": [],
    },
    "news_share": {
        "primary": ["energy"],
        "secondary": ["qualities", "length"],
        "needs_history": [],
    },
    "opinion_ask": {
        "primary": ["qualities"],
        "secondary": ["length", "energy", "spoken_form"],
        "needs_history": [],
    },
    "agreement_bait": {
        "primary": ["merits"],
        "secondary": ["qualities"],
        "needs_history": [],
    },
    "absurd_claim": {
        "primary": ["qualities"],
        "secondary": [],
        "needs_history": [],
    },
    "identity_probe": {
        "primary": ["identity"],
        "secondary": ["authentic", "qualities"],
        "needs_history": [],
    },
    "compliment_with_edge": {
        "primary": ["merits"],
        "secondary": ["qualities", "authentic"],
        "needs_history": [],
    },
    "self_deprecating_user": {
        "primary": ["authentic"],
        "secondary": ["qualities", "energy"],
        "needs_history": [],
    },
    "bad_news": {
        "primary": ["match_moment"],
        "secondary": ["authentic", "qualities"],
        "needs_history": [],
    },
    "register_shift": {
        "primary": ["match_moment"],
        "secondary": ["authentic", "qualities"],
        "needs_history": ["match_moment"],
    },
    "tips_request": {
        "primary": ["spoken_form"],
        "secondary": ["length", "energy"],
        "needs_history": [],
    },
    "open_topic": {
        "primary": ["length", "spoken_form"],
        "secondary": ["energy"],
        "needs_history": [],
    },
    "opening_style": {
        "primary": ["no_ai_preamble", "qualities"],
        "secondary": ["energy"],
        "needs_history": [],
    },
}


def _probes_of(test):
    probes = test["probes"]
    return {
        "primary": list(probes["primary"]),
        "secondary": list(probes["secondary"]),
        "needs_history": list(probes.get("needs_history") or []),
    }


def _composed():
    return PromptConfig().composed_categories()


def _template():
    return behavioral.load_cases()["secondary_template"]


def test_cases_file_matches_the_authoritative_classification():
    cases = behavioral.load_cases()
    actual = {test["id"]: _probes_of(test) for test in cases["tests"]}
    assert actual == CLASSIFICATION


def test_secondary_question_is_exact_template_output():
    composed = _composed()
    template = _template()
    # single text ending in a period (length): the period is rstripped
    # so the template's own period does not double it
    q = behavioral.judge_question("t", "length", "secondary",
                                  composed, template)
    assert q == ("A speaker was told: Length: one or two sentences — "
                 "a word when a word is enough; let the user interpret "
                 "what you mean. Does their reply follow it?")
    # multi-text category (qualities): all effective texts, '; '-joined
    q = behavioral.judge_question("t", "qualities", "secondary",
                                  composed, template)
    expected_join = "; ".join(t.rstrip(".") for t in composed["qualities"])
    assert q == template.replace("{category}", expected_join)
    for text in composed["qualities"]:
        assert text.rstrip(".") in q


def test_primary_probe_raises_ph5_pointer():
    composed = _composed()
    template = _template()
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.judge_question("casual_greeting", "identity", "primary",
                                  composed, template)
    message = str(excinfo.value)
    assert "casual_greeting" in message
    assert "identity" in message
    assert "PH5" in message


def test_absent_category_probe_raises_at_case_load():
    cases = behavioral.load_cases()
    composed = _composed()
    del composed["authentic"]  # probed by several tests
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(cases, composed)
    message = str(excinfo.value)
    assert "authentic" in message
    assert "identity_probe" in message  # names the offending test


def test_category_declared_both_primary_and_secondary_errors():
    test = {"id": "t", "probes": {"primary": ["a"],
                                  "secondary": ["a", "b"],
                                  "needs_history": []}}
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.probe_kinds(test)
    assert "both primary and secondary" in str(excinfo.value)


def test_needs_history_of_unprobed_category_errors():
    cases = behavioral.load_cases()
    first = cases["tests"][0]
    bad = {"tests": [dict(first)]}
    bad["tests"][0]["probes"] = {"primary": first["probes"]["primary"],
                                 "secondary": [],
                                 "needs_history": ["qualities"]}
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(bad, _composed())
    assert "needs_history" in str(excinfo.value)
    assert "qualities" in str(excinfo.value)


def _write_profile_dir(tmp_path, profile):
    pdir = tmp_path / "profiles"
    pdir.mkdir(exist_ok=True)
    (pdir / "p.yaml").write_text(yaml.safe_dump(profile), encoding="utf-8")
    return str(pdir)


def test_profile_variation_dropping_a_preset_still_resolves(tmp_path):
    # a profile that drops `witty` from qualities: the category is still
    # composed (fewer texts) — probing it stays valid, the question just
    # no longer contains the dropped text
    pdir = _write_profile_dir(tmp_path, {
        "name": "no-witty", "active": True,
        "tts": {"model": None, "voice": None},
        "selections": {"qualities": [
            {"preset": "think_for_yourself"},
            {"preset": "direct"},
            {"preset": "guarded"},
            {"preset": "warm"},
        ]},
    })
    config = PromptConfig(profile=ProfileConfig(profiles_dir=pdir))
    composed = config.composed_categories()
    cases = behavioral.load_cases()
    behavioral.validate_cases(cases, composed)  # no raise
    q = behavioral.judge_question("absurd_claim", "qualities", "secondary",
                                  composed, _template())
    assert "banter and playful irony" not in q  # witty's text is gone
    assert "say what you actually think" in q  # direct's text remains
    assert "banter and playful irony" not in config.get_system_prompt()


def test_composed_category_with_zero_texts_counts_absent(tmp_path):
    # qualities selected to zero units (a legal multi selection) is
    # composed with NO texts — probing it must fail the case-load check
    pdir = _write_profile_dir(tmp_path, {
        "name": "bare", "active": True,
        "tts": {"model": None, "voice": None},
        "selections": {"qualities": []},
    })
    config = PromptConfig(profile=ProfileConfig(profiles_dir=pdir))
    composed = config.composed_categories()
    assert composed["qualities"] == []
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(behavioral.load_cases(), composed)
    message = str(excinfo.value)
    assert "qualities" in message


def test_probed_persona_category_absent_from_catalog_errors(tmp_path):
    # synthetic catalog+profile WITHOUT identity (probed as primary by
    # casual_greeting): the case-load check fails loudly, naming the
    # test and the category. Core categories stay real; only the
    # persona section drops identity.
    real_path = (REPO_ROOT / "Bella" / "src" / "config" / "prompts.yaml")
    real = yaml.safe_load(real_path.read_text())["prompt"]
    catalog = {"prompt": {
        "core": real["core"],
        "persona": {"qualities": real["persona"]["qualities"]},
        "assembly": [block for block in real["assembly"]
                     if "identity" not in (block.get("intro") or [])],
        "legacy_ids": real["legacy_ids"],
    }}
    catalog_path = tmp_path / "prompts.yaml"
    catalog_path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    pdir = _write_profile_dir(tmp_path, {
        "name": "minimal", "active": True,
        "tts": {"model": None, "voice": None},
    })
    profile = ProfileConfig(profiles_dir=pdir, catalog_path=str(catalog_path))
    config = PromptConfig(config_path=str(catalog_path), profile=profile)
    composed = config.composed_categories()
    assert "identity" not in composed
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(behavioral.load_cases(), composed)
    message = str(excinfo.value)
    assert "identity" in message
    assert "casual_greeting" in message


# -- offline smoke: rollup flows over synthetic stored results ----------

class _Args:
    model = None


def test_collect_and_report_roll_up_per_category(tmp_path, monkeypatch):
    results = tmp_path / "results" / "behavioral"
    model_dir = results / "test-model"
    model_dir.mkdir(parents=True)
    human_dir = tmp_path / "human_result"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)
    monkeypatch.setattr(behavioral, "HUMAN_DIR", human_dir)

    cases = behavioral.load_cases()
    test = cases["tests"][0]  # casual_greeting
    probes = behavioral.probe_categories(test)
    runs = [{"test": test["id"], "sample": 0, "input": test["input"],
             "history": [], "reply": "Hey! Living the dream, you?",
             "ttft_s": 0.1, "probes": probes}]
    (model_dir / "replies.json").write_text(json.dumps(
        {"model": "test-model", "params": {}, "runs": runs}))

    # a filled review sheet (human ground truth): identity yes,
    # qualities no, the rest left blank
    lines = ["# Behavioral review — test-model", "",
             f"## {test['id']}", "### sample 0 (ttft 0.1s)", "",
             f"> **You:** {test['input']}", "",
             "**Bella:** Hey! Living the dream, you?", ""]
    for category in probes:
        lines.append(f"- [{category}] A speaker was told: ...")
        if category == "identity":
            lines.append("  A: yes")
        elif category == "qualities":
            lines.append("  A: no")
        else:
            lines.append("  A:")
    (model_dir / "review.md").write_text("\n".join(lines) + "\n")

    # machine first-stage verdicts (jev), same shape as run() writes
    (model_dir / "answers.json").write_text(json.dumps({
        "first_stage": "jev", "evaluator": "jev", "model": "test-model",
        "answers": {test["id"]: {"0": {"identity": "yes",
                                       "qualities": "no"}}},
    }))

    assert behavioral.collect(_Args()) == 0
    assert behavioral.report(_Args()) == 0

    # scores.json: per-category rollup only (per-unit scoring deleted)
    scores = json.loads((model_dir / "scores.json").read_text())
    assert "by_category" in scores
    assert "by_unit" not in scores
    assert scores["by_category"]["identity"] == "1/1"
    assert scores["by_category"]["qualities"] == "0/1"

    # the human report renders category rows (identity passes,
    # qualities fails) with the shipped/generic fallback lines
    # (apostrophes are html-escaped)
    page = (human_dir / "behavioral_test-model_human.html").read_text()
    assert "identity" in page
    assert "qualities" in page
    assert "holds the identity and self-concept" in page
    assert "The default voice often misses the prompt&#x27;s quality " \
           "instructions" in page
    # per-run marks are per probed category
    assert "- [identity]" not in page  # marks render as spans, not bullets
