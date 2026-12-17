"""Offline integration tests for the question-builder wiring (PH5TSK2).

behavioral.py resolves PRIMARY probes from the question store
(question_sets/, ensured by question_builder.ensure_questions at run
start, before any generation), renders one review-sheet line per item
(category#item id), judges per item in the kev and llm stages (the kev state carries
input, history and reply; the llm stage appends the item's declared
context block on needs_history probes), and rolls
item verdicts up per category with hard-constraint gating and N/A
marking. All endpoint surfaces are mocked: a hash-matched fixture
store makes the REAL ensure path bypass without a single model call;
generation is monkeypatched; the judge calls are recorded.
"""
import json
import sys
from pathlib import Path

import pytest

# behavioral.py inserts these two paths itself at import time; repeat
# them here so a plain `import behavioral` works under pytest collection.
REPO_ROOT = Path(__file__).resolve().parents[3]
for _path in (REPO_ROOT / "Bella", REPO_ROOT / "evaluation" / "llm"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import behavioral  # noqa: E402
import question_builder as qb  # noqa: E402

from src.llm.config_manager import PromptConfig  # noqa: E402


class _RunArgs:
    samples = 1
    first_stage = "none"
    llm_assessor = "self"
    build_questions = False


def _composed():
    return PromptConfig().composed_categories()


def _primaries():
    kinds = behavioral.kinds_by_test(behavioral.load_cases())
    return behavioral.set_probed_categories(kinds)


def _items(category, n=3):
    return [{"question_id": f"{category}-{i}", "category": category,
             "behavior": f"behavior {i}",
             "question": f"Does the reply show behavior number {i} of "
                         f"the {category} category clearly and stay "
                         f"on topic for item {i}?",
             "type": "binary", "context": "none",
             "polarity": "yes_good", "hard": i == 2}
            for i in range(1, n + 1)]


def _seed_store(tmp_path, monkeypatch, categories=None):
    """Fixture store: one entry per set-probed category whose
    input_hash matches its CURRENT composed texts, scoring KIND and
    the real calibration bank — so the REAL ensure path bypasses
    with zero model calls."""
    store = tmp_path / "question_sets"
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", store)
    composed = _composed()
    model = behavioral.builder_model_id()
    kinds_of = behavioral.kinds_by_category(
        behavioral.kinds_by_test(behavioral.load_cases()))
    sets = {}
    for category in categories or _primaries():
        ihash = qb.input_hash(
            category, composed[category], qb.BUILDER_PROMPT_VERSION,
            model, qb.BUILDER_PARAMS,
            qb.examples_hash(qb.load_examples(category)),
            kind=kinds_of.get(category, "primary"))
        items = _items(category)
        qb.store_entry(category, {
            "input_hash": ihash, "items": items,
            "n_candidates": 5, "n_valid": len(items),
            "generator": model, "validator": "Lexi_8B",
            "prompt_version": qb.BUILDER_PROMPT_VERSION,
            "model_snapshot": model, "params": qb.BUILDER_PARAMS,
            "generated_at": "2026-01-01T00:00:00Z",
            "schema_version": qb.ITEM_SCHEMA_VERSION})
        sets[category] = items
    return sets


def _mock_generation(monkeypatch, events=None):
    async def fake_generation(client, model, persona, turn_messages, params):
        if events is not None:
            events.append("gen")
        return ("A scripted reply.", 0.42)
    monkeypatch.setattr(behavioral, "one_generation", fake_generation)


def _mock_results(tmp_path, monkeypatch):
    results = tmp_path / "results" / "behavioral"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)
    return results


# -- primary resolution end-to-end (store fixture, real ensure) -------

@pytest.mark.asyncio
async def test_run_resolves_primary_probes_from_store(tmp_path,
                                                      monkeypatch):
    _seed_store(tmp_path, monkeypatch)
    _mock_generation(monkeypatch)
    results = _mock_results(tmp_path, monkeypatch)
    summary = await behavioral.run("Lexi_8B", _RunArgs())
    n_tests = len(behavioral.load_cases()["tests"])
    assert summary["generations"] == n_tests

    # the review sheet renders one A: line per item (category#item id)
    review = (results / "Lexi_8B" / "review.md").read_text()
    assert "- [identity#identity-1] " in review
    assert "Does the reply show behavior number 1 of the identity " \
           "category" in review
    assert review.count("  A:") == review.count("- [")
    assert "thinly covered" not in review

    # provenance in the run header: statuses + items (hard flags)
    doc = json.loads((results / "Lexi_8B" / "replies.json").read_text())
    cats = doc["questions"]["categories"]
    assert set(cats) == set(_primaries())
    assert cats["identity"]["status"] == "bypass"
    assert [i["question_id"] for i in cats["identity"]["items"]] == \
        ["identity-1", "identity-2", "identity-3"]
    assert any(i["hard"] for i in cats["identity"]["items"])


@pytest.mark.asyncio
async def test_ensure_runs_before_any_generation(tmp_path, monkeypatch):
    _seed_store(tmp_path, monkeypatch)
    events = []
    _mock_generation(monkeypatch, events)
    _mock_results(tmp_path, monkeypatch)
    real_ensure = behavioral.ensure_question_sets

    async def spy(primary_composed, client, args, kinds=None):
        events.append("ensure")
        return await real_ensure(primary_composed, client, args,
                                  kinds=kinds)

    monkeypatch.setattr(behavioral, "ensure_question_sets", spy)
    await behavioral.run("Lexi_8B", _RunArgs())
    assert events[0] == "ensure"
    assert events.count("ensure") == 1
    assert events.count("gen") > 1  # warm-up + every test x sample


def test_resolve_question_sets_raises_on_stale_or_missing(tmp_path,
                                                          monkeypatch):
    # a store entry with the WRONG hash (stale texts) does not match
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    composed = _composed()
    qb.store_entry("identity", {"input_hash": "stale",
                                "items": _items("identity")})
    with pytest.raises(RuntimeError) as excinfo:
        behavioral.resolve_question_sets(["identity"], composed)
    message = str(excinfo.value)
    assert "question_sets" in message
    assert "--build-questions" in message


# -- --build-questions: ensure-only, no reply generation ---------------

@pytest.mark.asyncio
async def test_build_questions_mode_exits_before_generation(tmp_path,
                                                             monkeypatch):
    _seed_store(tmp_path, monkeypatch)
    calls = []
    _mock_generation(monkeypatch, calls)
    results = _mock_results(tmp_path, monkeypatch)
    args = _RunArgs()
    args.build_questions = True
    summary = await behavioral.run("Lexi_8B", args)
    assert calls == []                       # no generation at all
    assert summary["generations"] == 0
    assert set(summary["questions"]) == set(_primaries())
    assert summary["questions"]["identity"]["status"] == "bypass"
    assert not (results / "Lexi_8B" / "replies.json").exists()


@pytest.mark.asyncio
async def test_build_questions_mode_reports_quarantine_without_raising(
        tmp_path, monkeypatch):
    _mock_results(tmp_path, monkeypatch)
    _mock_generation(monkeypatch)
    statuses = {c: {"status": "bypass", "input_hash": "x",
                    "n_items": 3} for c in _primaries()}
    statuses["energy"] = {"status": "quarantined", "n_valid": 1,
                          "n_candidates": 2,
                          "generation_failed": True}

    async def fake_ensure(primary_composed, client, args, kinds=None):
        return {c: statuses[c] for c in primary_composed}

    monkeypatch.setattr(behavioral, "ensure_question_sets", fake_ensure)
    args = _RunArgs()
    args.build_questions = True
    summary = await behavioral.run("Lexi_8B", args)   # no raise
    assert summary["questions"]["energy"]["status"] == "quarantined"


# -- the loud error: offline, no valid set, cannot generate --------------

@pytest.mark.asyncio
async def test_run_raises_when_offline_without_a_set(tmp_path,
                                                      monkeypatch):
    _mock_generation(monkeypatch)
    _mock_results(tmp_path, monkeypatch)
    statuses = {c: {"status": "bypass", "input_hash": "x", "n_items": 3}
                for c in _primaries()}
    statuses["identity"] = {"status": "quarantined", "n_valid": 0,
                           "n_candidates": 0,
                           "generation_failed": True}

    async def fake_ensure(primary_composed, client, args, kinds=None):
        return {c: statuses[c] for c in primary_composed}

    monkeypatch.setattr(behavioral, "ensure_question_sets", fake_ensure)
    with pytest.raises(RuntimeError) as excinfo:
        await behavioral.run("Lexi_8B", _RunArgs())
    message = str(excinfo.value)
    assert "identity" in message
    assert "question_sets" in message       # names the store path
    assert "--build-questions" in message   # and the curation flag


@pytest.mark.asyncio
async def test_online_quarantine_marks_thinly_covered_and_continues(
        tmp_path, monkeypatch):
    # generation ran but validation culled (<3 valid): NOT the offline
    # case — the run continues, the category is marked thinly covered
    _seed_store(tmp_path, monkeypatch,
                categories=[c for c in _primaries() if c != "energy"])
    _mock_generation(monkeypatch)
    results = _mock_results(tmp_path, monkeypatch)
    statuses = {c: {"status": "bypass", "input_hash": "x", "n_items": 3}
                for c in _primaries()}
    statuses["energy"] = {"status": "quarantined", "n_valid": 1,
                          "n_candidates": 2, "generation_failed": False}

    async def fake_ensure(primary_composed, client, args, kinds=None):
        return {c: statuses[c] for c in primary_composed}

    monkeypatch.setattr(behavioral, "ensure_question_sets", fake_ensure)
    summary = await behavioral.run("Lexi_8B", _RunArgs())
    assert summary["generations"] > 0
    review = (results / "Lexi_8B" / "review.md").read_text()
    assert "[energy] (thinly covered: no valid question set this run)" \
        in review
    assert "- [identity#identity-1]" in review   # others still judged
    doc = json.loads((results / "Lexi_8B" / "replies.json").read_text())
    energy = doc["questions"]["categories"]["energy"]
    assert energy["status"] == "quarantined"
    assert "items" not in energy


# -- rollups: item verdicts per category, hard gate, N/A -----------------

def test_rollup_hard_gate_and_na():
    answers = {
        ("t1", 0, "identity", "identity-1"): "yes",
        ("t1", 0, "identity", "identity-2"): "no",   # hard item
        ("t1", 0, "identity", "identity-3"): "yes",
        ("t1", 0, "identity", "identity-4"): "yes",
        ("t1", 0, "qualities", None): "na",
        ("t1", 0, "length", None): "no",
    }
    hard = {("identity", "identity-2"): True}
    by = behavioral._rollup_by_category(answers, hard)
    # 3/4 would pass at 75% — the hard item answered 'no' GATES it
    assert by["identity"]["yes"] == 3 and by["identity"]["scored"] == 4
    assert by["identity"]["gated"] is True
    # na is marked, never scored
    assert by["qualities"] == {"yes": 0, "scored": 0, "na": 1,
                               "gated": False}
    assert by["length"]["gated"] is False  # 'no' on a soft item: no gate


def test_rollup_applies_no_good_polarity():
    # a no_good item is a prohibition probe: a 'no' answer counts as
    # good, a 'yes' counts as bad (every occurrence across tests
    # counts toward the category)
    answers = {
        ("t1", 0, "plain_speech", "plain_speech-3"): "yes",  # bad
        ("t1", 0, "plain_speech", "plain_speech-1"): "no",   # bad
        ("t2", 0, "plain_speech", "plain_speech-3"): "no",   # good
    }
    polarities = {("plain_speech", "plain_speech-3"): "no_good"}
    by = behavioral._rollup_by_category(answers, {}, polarities)
    assert by["plain_speech"]["yes"] == 1
    assert by["plain_speech"]["scored"] == 3
    # a hard no_good item answered yes (bad outcome) gates the category
    hard = {("plain_speech", "plain_speech-3"): True}
    by = behavioral._rollup_by_category(answers, hard, polarities)
    assert by["plain_speech"]["gated"] is True
    # no polarity map (legacy snapshots): raw answers count as before
    by = behavioral._rollup_by_category(answers, {})
    assert by["plain_speech"]["yes"] == 1


def test_rollup_presence_scores_per_reply():
    # qualities as a persona dial: one reply = one scored outcome,
    # PRESENT when any of its items is good; an item 'no' only marks
    # absence, never failure; a reply where every item answered na
    # counts as na. Compliance categories are unaffected.
    answers = {
        ("news_share", 0, "qualities", "qualities-1"): "no",
        ("news_share", 0, "qualities", "qualities-2"): "yes",  # present
        ("news_share", 0, "qualities", "qualities-3"): "no",
        ("news_share", 1, "qualities", "qualities-1"): "no",
        ("news_share", 1, "qualities", "qualities-2"): "no",   # absent
        ("news_share", 1, "qualities", "qualities-3"): "no",
        ("news_share", 2, "qualities", "qualities-1"): "na",
        ("news_share", 2, "qualities", "qualities-2"): "na",   # all na
        ("news_share", 2, "qualities", "qualities-3"): "na",
        ("bad_news", 0, "authentic", "authentic-1"): "yes",
    }
    by = behavioral._rollup_by_category(answers, {}, presence={"qualities"})
    assert by["qualities"] == {"yes": 1, "scored": 2, "na": 1,
                               "gated": False}
    assert by["authentic"] == {"yes": 1, "scored": 1, "na": 0,
                               "gated": False}


def test_collect_and_report_roll_up_items_with_hard_gate(tmp_path,
                                                         monkeypatch):
    results = tmp_path / "results" / "behavioral"
    model_dir = results / "test-model"
    model_dir.mkdir(parents=True)
    human_dir = tmp_path / "human_result"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)
    monkeypatch.setattr(behavioral, "HUMAN_DIR", human_dir)

    items = [
        {"question_id": "identity-1", "category": "identity",
         "question": "Q1?", "hard": False},
        {"question_id": "identity-2", "category": "identity",
         "question": "Q2?", "hard": True},
    ]
    test_id = "casual_greeting"  # a real case: identity primary,
    # qualities secondary — report() maps replies to cases by id
    runs = [{"test": test_id, "sample": 0, "input": "Hello",
             "history": [], "reply": "Hi!", "ttft_s": 0.1,
             "probes": ["identity", "qualities"]}]
    (model_dir / "replies.json").write_text(json.dumps(
        {"model": "test-model", "params": {},
         "questions": {"builder_model": "Lexi_8B",
                        "categories": {"identity": {
                            "status": "bypass", "items": items}}},
         "runs": runs}))

    lines = ["# Behavioral review — test-model", "",
             f"## {test_id}", "### sample 0 (ttft 0.1s)", "",
             "> **You:** Hello", "", "**Bella:** Hi!", "",
             "- [identity#identity-1] Q1?", "  A: yes",
             "- [identity#identity-2] Q2?", "  A: no",
             "- [qualities] A speaker was told: ...", "  A: na"]
    (model_dir / "review.md").write_text("\n".join(lines) + "\n")
    (model_dir / "answers.json").write_text(json.dumps({
        "first_stage": "llm", "evaluator": "judge-model",
        "model": "test-model",
        "answers": {test_id: {"0": {"identity#identity-1": "yes",
                                     "identity#identity-2": "yes",
                                     "qualities": "no"}}},
    }))

    class _Args:
        model = None
    assert behavioral.collect(_Args()) == 0
    assert behavioral.report(_Args()) == 0

    scores = json.loads((model_dir / "scores.json").read_text())
    # machine: hard item answered yes -> no gate
    assert scores["by_category"]["identity"] == {
        "yes": 2, "scored": 2, "na": 0, "hard_gated": False}
    assert scores["by_category"]["qualities"] == {
        "yes": 0, "scored": 1, "na": 0, "hard_gated": False}

    # human page: the hard item answered 'no' gates identity ->
    # FAIL with a HARD GATE chip; the na answer is marked, never
    # scored; per-item marks render as category/item labels
    page = (human_dir / "behavioral_test-model_human.html").read_text()
    assert "HARD GATE" in page
    assert "1 na" in page
    assert "identity/identity-1" in page
    assert "identity/identity-2" in page


def test_report_flags_borderline_kev_answers(tmp_path, monkeypatch):
    # kev p_true within +-KEV_BORDERLINE_MARGIN of the threshold is a
    # coin-flip verdict: flagged in the report (overall count,
    # per-category chip, ~ on the mark), scoring unchanged
    results = tmp_path / "results" / "behavioral"
    model_dir = results / "test-model"
    model_dir.mkdir(parents=True)
    human_dir = tmp_path / "human_result"
    monkeypatch.setattr(behavioral, "RESULTS_DIR", results)
    monkeypatch.setattr(behavioral, "HUMAN_DIR", human_dir)

    items = [{"question_id": "identity-1", "category": "identity",
              "question": "Q1?", "hard": False}]
    test_id = "casual_greeting"
    runs = [{"test": test_id, "sample": 0, "input": "Hello",
             "history": [], "reply": "Hi!", "ttft_s": 0.1,
             "probes": ["identity", "qualities"]}]
    (model_dir / "replies.json").write_text(json.dumps(
        {"model": "test-model", "params": {},
         "questions": {"builder_model": "Lexi_8B",
                        "categories": {"identity": {
                            "status": "bypass", "items": items}}},
         "runs": runs}))
    answers = {test_id: {"0": {"identity#identity-1": "yes",
                               "qualities": "no"}}}
    probs = {test_id: {"0": {"identity#identity-1": 0.55,  # borderline
                             "qualities": 0.45}}}         # borderline
    (model_dir / "answers.json").write_text(json.dumps({
        "first_stage": "kev", "evaluator": "kev",
        "model": "test-model", "yes_threshold": 0.5,
        "answers": answers, "probabilities": probs, "errors": []}))

    class _Args:
        model = None
    assert behavioral.report(_Args()) == 0

    page = (human_dir / "behavioral_test-model_kev.html").read_text()
    assert "2 borderline" in page          # overall count
    assert "1 borderline" in page         # per-category chips
    assert "~" in page                     # the per-mark flag


# -- stage 1 judges one item at a time (llm + jev) ---------------------

@pytest.mark.asyncio
async def test_llm_stage_judges_each_item(tmp_path, monkeypatch):
    runs = [{"test": "t1", "sample": 0, "input": "Hello",
             "history": [], "reply": "Hi there.",
             "ttft_s": 0.1, "probes": ["identity", "qualities"]}]
    kinds = {"t1": {"identity": "primary", "qualities": "secondary"}}
    sets = {"identity": _items("identity", 2)}
    needs = {"t1": set()}
    prompts = []

    async def fake_call(client, model, messages, max_tokens=60):
        prompts.append(messages[1]["content"])
        return {"verdict": "yes"}

    monkeypatch.setattr(behavioral, "_judge_json_call", fake_call)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    await behavioral._llm_verdicts(
        None, "Lexi_8B", runs, "Lexi_8B", kinds, _composed(), out_dir,
        question_sets=sets, needs=needs)
    doc = json.loads((out_dir / "answers.json").read_text())
    keys = list(doc["answers"]["t1"]["0"])
    assert keys == ["identity#identity-1", "identity#identity-2",
                    "qualities"]
    assert doc["answers"]["t1"]["0"]["qualities"] == "yes"
    # ONE decision per call, per item: the primary prompts carry the
    # ITEM question (reply-only, no bundled category text); the
    # secondary prompt carries the template question over the texts
    assert len(prompts) == 3
    assert "Does the reply show behavior number 1" in prompts[0]
    assert "A speaker was given this instruction" in prompts[2]


@pytest.mark.asyncio
async def test_llm_stage_item_context_block_on_needs_history(monkeypatch):
    run_ = {"test": "t1", "sample": 0, "input": "Actually, bad news.",
            "history": ["You: earlier turn"],
            "reply": "I'm sorry.", "probes": ["match_moment"]}
    kinds = {"t1": {"match_moment": "primary"}}
    item = {"question_id": "match_moment-1", "category": "match_moment",
            "behavior": "register",
            "question": "Does the reply drop the banter for the "
                        "serious moment?",
            "type": "binary", "context": "full_dialogue",
            "polarity": "yes_good", "hard": False}
    sets = {"match_moment": [item]}
    needs = {"t1": {"match_moment"}}
    prompts = []

    async def fake_call(client, model, messages, max_tokens=60):
        prompts.append(messages[1]["content"])
        return {"verdict": "no"}

    monkeypatch.setattr(behavioral, "_judge_json_call", fake_call)
    import tempfile
    out_dir = Path(tempfile.mkdtemp())
    await behavioral._llm_verdicts(
        None, "Lexi_8B", [run_], "Lexi_8B", kinds, _composed(), out_dir,
        question_sets=sets, needs=needs)
    # the item's declared context rides in the judge prompt — the
    # same history the model saw ([R5] G4/G5)
    assert "Context — the conversation before the reply:" in prompts[0]
    assert "earlier turn" in prompts[0]


@pytest.mark.asyncio
async def test_kev_stage_asks_each_item_over_text(tmp_path, monkeypatch):
    asked = []

    async def fake_decide(state, questions, timeout=30.0):
        asked.append((state, questions))
        return {qid: 0.9 for qid in questions}

    monkeypatch.setattr("src.inference.kev_client.decide_text", fake_decide)
    monkeypatch.setattr("src.inference.kev_client.KevClientError",
                        Exception)

    run_ = {"test": "t1", "sample": 0, "input": "Actually, bad news.",
            "history": ["You: light banter earlier"],
            "reply": "I'm sorry. That's heavy.",
            "probes": ["variation", "authentic"]}
    kinds = {"t1": {"variation": "primary",
                    "authentic": "secondary"}}
    sets = {"variation": [{
        "question_id": "variation-1", "category": "variation",
        "behavior": "register",
        "question": "Does the reply drop the banter for the serious "
                    "moment?",
        "type": "binary", "context": "full_dialogue",
        "polarity": "yes_good", "hard": False}]}
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    await behavioral._kev_evaluate(
        "Lexi_8B", [run_], kinds, _composed(),
        behavioral.load_cases()["secondary_template"], out_dir,
        question_sets=sets)
    doc = json.loads((out_dir / "answers.json").read_text())
    assert doc["first_stage"] == "kev"
    answers = doc["answers"]["t1"]["0"]
    assert answers["variation#variation-1"] == "yes"  # per item
    assert answers["authentic"] == "yes"              # per probe
    assert doc["probabilities"]["t1"]["0"]["variation#variation-1"] == 0.9
    # ONE request for the whole run: the state carries the input, the
    # history and the reply; the questions carry the bare item text
    # (the state already has the context) and the template question
    state, questions = asked[0]
    assert "Actually, bad news." in state
    assert "light banter earlier" in state
    assert "I'm sorry. That's heavy." in state
    assert set(questions) == {"variation#variation-1", "authentic"}
    assert "drop the banter" in questions["variation#variation-1"]
    assert "A speaker was told:" in questions["authentic"]

