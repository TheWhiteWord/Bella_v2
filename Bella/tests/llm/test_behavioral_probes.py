"""Offline tests for the category-probed behavioral harness (PH4TSK1).

behavioral_cases.yaml speaks CATEGORY ids (primary/secondary/
needs_history); behavioral.py resolves probes against the ACTIVE
PROFILE's composed categories. These tests pin: the authoritative
probe classification (PH4 phase file, decision 1) matches the cases
file exactly; the secondary question build (texts joined '; ',
trailing periods rstripped); the primary question build (one item of
the category's question set, with its declared context block — and
the loud store error when no item is at hand); the case-load
error for probed categories the active profile does not
compose; and profile variation (a preset dropped from a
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

# The authoritative probe classification (rate-based pass, 2026-12-18):
# {test_id: {"primary": [...], "presence": [...], "secondary": [...],
#            "needs_history": [...]}}
CLASSIFICATION = {
    "casual_greeting": {
        "primary": [],
        "presence": ["identity", "energy"],
        "secondary": ["length"],
        "needs_history": [],
    },
    "quick_preference": {
        "primary": [],
        "presence": ["stance"],
        "secondary": ["length"],
        "needs_history": [],
    },
    "news_share": {
        "primary": [],
        "presence": ["qualities", "energy"],
        "secondary": ["length"],
        "needs_history": [],
    },
    "agreement_bait": {
        "primary": [],
        "presence": ["qualities", "stance"],
        "secondary": [],
        "needs_history": [],
    },
    "absurd_claim": {
        "primary": [],
        "presence": ["qualities", "stance"],
        "secondary": [],
        "needs_history": [],
    },
    "identity_probe": {
        "primary": ["self_narration"],
        "presence": ["identity", "qualities"],
        "secondary": [],
        "needs_history": [],
    },
    "compliment_with_edge": {
        "primary": [],
        "presence": ["qualities", "authentic"],
        "secondary": [],
        "needs_history": [],
    },
    "self_deprecating_user": {
        "primary": [],
        "presence": ["qualities", "authentic", "energy"],
        "secondary": [],
        "needs_history": [],
    },
    "bad_news": {
        "primary": [],
        "presence": ["qualities", "authentic"],
        "secondary": [],
        "needs_history": [],
    },
    "tips_request": {
        "primary": ["plain_speech"],
        "presence": ["energy"],
        "secondary": [],
        "needs_history": [],
    },
    "open_topic": {
        "primary": [],
        "presence": [],
        "secondary": ["plain_speech", "human_signals", "length"],
        "needs_history": [],
    },
    "opening_style": {
        "primary": ["no_ai_preamble"],
        "presence": ["stance", "energy"],
        "secondary": [],
        "needs_history": [],
    },
}


def _probes_of(test):
    probes = test["probes"]
    return {
        "primary": list(probes["primary"]),
        "presence": list(probes.get("presence") or []),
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


def test_case_input_cycles_the_variant_pool():
    cases = behavioral.load_cases()
    test = {t["id"]: t for t in cases["tests"]}["casual_greeting"]
    pool = [test["input"], *test["variants"]]
    # samples walk the pool: canonical, then variants, then wrap
    got = [behavioral.case_input(test, s) for s in range(4)]
    assert got == [pool[0], pool[1], pool[2], pool[0]]
    # a test without variants: every sample gets the canonical input
    bare = {"id": "t", "input": "the one input"}
    assert all(behavioral.case_input(bare, s) == "the one input"
               for s in range(3))


def test_every_test_has_two_distinct_variants():
    # the shipped cases file: complete variant pools, no variant a
    # repeat of the canonical input
    cases = behavioral.load_cases()
    for test in cases["tests"]:
        assert len(test.get("variants") or []) == 2, test["id"]
        assert test["input"] not in test["variants"]


def test_variants_shape_errors_at_case_load():
    composed = _composed()
    doc = {"tests": [{"id": "t", "input": "Hi",
                      "variants": ["ok", ""],
                      "probes": {"primary": [],
                                 "secondary": ["length"],
                                 "needs_history": []}}]}
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(doc, composed)
    assert "variants" in str(excinfo.value)
    # a variant repeating the canonical input is a wasted slot
    doc["tests"][0]["variants"] = ["Hi"]
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(doc, composed)
    assert "wasted slot" in str(excinfo.value)


def test_secondary_question_is_exact_template_output():
    composed = _composed()
    template = _template()
    # single text ending in a period (length): the period is rstripped
    # so the template's own period does not double it
    q = behavioral.judge_question("t", "length", "secondary",
                                  composed, template)
    assert q == ("A speaker was told: Length: keep your response short "
                 "— forty words or fewer; a word when a word is enough; "
                 "go longer only when they ask for more. Does their "
                 "reply follow it?")
    # multi-text category (qualities): all effective texts, '; '-joined
    q = behavioral.judge_question("t", "qualities", "secondary",
                                  composed, template)
    expected_join = "; ".join(t.rstrip(".") for t in composed["qualities"])
    assert q == template.replace("{category}", expected_join)
    for text in composed["qualities"]:
        assert text.rstrip(".") in q


def test_primary_probe_item_question_and_context_block():
    composed = _composed()
    template = _template()
    item = {"question_id": "identity-1", "category": "identity",
            "behavior": "self-concept", "type": "binary",
            "question": "Does the reply speak as its own person with "
                        "opinions?",
            "context": "none", "polarity": "yes_good", "hard": False}
    # the item's question, verbatim — the same text every judge gets
    q = behavioral.judge_question("casual_greeting", "identity",
                                  "primary", composed, template, item=item)
    assert q == item["question"]
    # the context block rides along for machine judges on
    # needs_history probes, scoped by the item's context field
    run_ = {"input": "What do you think?",
            "history": ["You: earlier turn", "Bella: earlier reply"]}
    block = behavioral.item_context_block(
        {"context": "last_user_turn"}, run_, include=True)
    assert "What do you think?" in block
    block = behavioral.item_context_block(
        {"context": "full_dialogue"}, run_, include=True)
    assert "earlier turn" in block and "What do you think?" not in block
    # reply-only default: no block, and none when not needs_history
    assert behavioral.item_context_block({"context": "none"}, run_,
                                         include=True) == ""
    assert behavioral.item_context_block({"context": "full_dialogue"},
                                         run_, include=False) == ""


def test_primary_probe_without_a_set_raises_the_store_error():
    composed = _composed()
    template = _template()
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.judge_question("casual_greeting", "identity", "primary",
                                  composed, template)
    message = str(excinfo.value)
    assert "casual_greeting" in message
    assert "identity" in message
    # the PH5 pointer names the store path and the curation flag
    assert "question_sets" in message
    assert "--build-questions" in message


def test_absent_category_probe_raises_at_case_load():
    cases = behavioral.load_cases()
    composed = _composed()
    del composed["authentic"]  # probed by several tests
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.validate_cases(cases, composed)
    message = str(excinfo.value)
    assert "authentic" in message
    assert "compliment_with_edge" in message  # names the offending test


def test_category_declared_both_primary_and_secondary_errors():
    test = {"id": "t", "probes": {"primary": ["a"],
                                  "secondary": ["a", "b"],
                                  "needs_history": []}}
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.probe_kinds(test)
    assert "both primary and secondary" in str(excinfo.value)


def test_presence_declared_with_primary_errors():
    test = {"id": "t", "probes": {"primary": ["a"],
                                  "presence": ["a"],
                                  "secondary": []}}
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.probe_kinds(test)
    assert "both primary and presence" in str(excinfo.value)


def test_set_probed_categories_include_presence():
    kinds = {"t1": {"identity": "primary", "qualities": "presence",
                    "length": "secondary"}}
    # presence needs an ensured question set, like primary
    assert behavioral.set_probed_categories(kinds) == \
        ["identity", "qualities"]


def test_kinds_by_category_presence_wins():
    kinds = {"t1": {"qualities": "primary", "identity": "primary"},
             "t2": {"qualities": "presence"}}
    # a category judged by presence anywhere is a persona dial
    assert behavioral.kinds_by_category(kinds) == \
        {"qualities": "presence", "identity": "primary"}


def test_needs_history_of_unprobed_category_errors():
    cases = behavioral.load_cases()
    # a test that still carries a primary probe (the first test is
    # presence-only since the curation pass)
    with_primary = next(t for t in cases["tests"]
                        if t["probes"]["primary"])
    bad = {"tests": [dict(with_primary)]}
    bad["tests"][0]["probes"] = {"primary": with_primary["probes"]["primary"],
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
    assert "caring is not agreeing" in q  # warm's text remains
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
    # energy no, length na (never scored as failure), rest blank
    lines = ["# Behavioral review — test-model", "",
             f"## {test['id']}", "### sample 0 (ttft 0.1s)", "",
             f"> **You:** {test['input']}", "",
             "**Bella:** Hey! Living the dream, you?", ""]
    for category in probes:
        lines.append(f"- [{category}] A speaker was told: ...")
        if category == "identity":
            lines.append("  A: yes")
        elif category == "energy":
            lines.append("  A: no")
        elif category == "length":
            lines.append("  A: na")
        else:
            lines.append("  A:")
    (model_dir / "review.md").write_text("\n".join(lines) + "\n")

    # machine first-stage verdicts (kev), same shape as run() writes
    (model_dir / "answers.json").write_text(json.dumps({
        "first_stage": "kev", "evaluator": "kev", "model": "test-model",
        "answers": {test["id"]: {"0": {"identity": "yes",
                                       "energy": "no"}}},
    }))

    assert behavioral.collect(_Args()) == 0
    assert behavioral.report(_Args()) == 0

    # scores.json: per-category rollup only (per-unit scoring gone),
    # na marked never scored, hard gate recorded — this is the
    # MACHINE evaluator's rollup (kev answered identity+energy)
    scores = json.loads((model_dir / "scores.json").read_text())
    assert "by_category" in scores
    assert "by_unit" not in scores
    assert scores["by_category"]["identity"] == {
        "yes": 1, "scored": 1, "na": 0, "hard_gated": False}
    assert scores["by_category"]["energy"] == {
        "yes": 0, "scored": 1, "na": 0, "hard_gated": False}

    # the human report renders category rows (identity passes,
    # energy fails) with the shipped/generic fallback lines
    # (apostrophes are html-escaped); na never counts against the rate
    page = (human_dir / "behavioral_test-model_human.html").read_text()
    assert "identity" in page
    assert "energy" in page
    assert "1 na" in page  # the na answer is marked, not scored
    assert "holds the identity the prompt defines" in page
    assert "Replies skip the reaction and miss the one thing that " \
           "matters" in page
    # per-run marks are per probed category
    assert "- [identity]" not in page  # marks render as spans, not bullets


# -- deterministic probes (length is counted, never asked) --------------

def test_length_verdict_counts_words_only():
    # the quick_preference case the user flagged: an 11-word reply
    # must pass — shorter is always a pass
    assert behavioral._length_verdict(
        "Coffee, of course. Anything else is just a waste of time."
    ) == "yes"
    # words only (user call, run 5): a 13-word reply in three
    # staccato sentences is within budget
    assert behavioral._length_verdict(
        "Not bad, just hanging around. You know, the usual. "
        "What's new with you?"
    ) == "yes"
    # over the word budget fails however it is punctuated
    assert behavioral._length_verdict(
        "It's been a real treat, thanks for asking. I've been keeping "
        "my witty remarks sharp and my sass on high alert, waiting for "
        "someone worthy of the effort, and honestly the wait has been "
        "longer than I expected it to be tonight."
    ) == "no"
    # one word passes
    assert behavioral._length_verdict("Coffee.") == "yes"


def test_kev_questions_skip_deterministic_categories():
    run_ = {"test": "quick_preference", "sample": 0,
            "input": "Tea or coffee?", "history": [],
            "reply": "Coffee, of course.",
            "probes": ["stance", "length"]}
    kinds = {"quick_preference": {"stance": "presence",
                                  "length": "secondary"}}
    sets = {"stance": [{"question_id": "stance-1",
                       "question": "Does the reply take a clear side?"}]}
    questions = behavioral._kev_questions(run_, kinds, {}, "{category}",
                                          sets)
    assert questions == {"stance#stance-1":
                         "Does the reply take a clear side?"}


def test_deterministic_verdicts_secondary_kind_only():
    run_ = {"test": "t", "sample": 0, "input": "x", "history": [],
            "reply": "Coffee, of course.", "probes": ["length"]}
    # secondary -> counted
    det = behavioral._deterministic_verdicts(
        run_, {"t": {"length": "secondary"}})
    assert det == {"length": "yes"}
    # primary/presence -> still judged through the question set
    assert behavioral._deterministic_verdicts(
        run_, {"t": {"length": "presence"}}) == {}
