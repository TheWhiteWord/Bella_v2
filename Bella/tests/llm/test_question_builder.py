"""Offline tests for evaluation/llm/question_builder.py (PH5TSK1).

ALL model calls are mocked at the httpx transport boundary via
httpx.MockTransport (the same pattern used in Bella/tests/inference/):
no network, no live endpoint.  The mock handler distinguishes builder
calls from validator calls by the system-prompt content.
"""
import json
import sys
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
for _path in (REPO_ROOT / "evaluation" / "llm",):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import question_builder as qb  # noqa: E402

MODEL = "Lexi_8B"
TEXTS = [
    "Answer in one short paragraph unless asked for a list.",
    "Never invent facts; say so when you don't know.",
]


def _item(qid="qualities-1", behavior="brevity",
          question="Does the reply stay under three sentences?",
          context="none", hard=False, **extra):
    item = {
        "question_id": qid, "category": "qualities", "behavior": behavior,
        "question": question, "type": "binary", "context": context,
        "polarity": "yes_good", "hard": hard,
    }
    item.update(extra)
    return item


def _chat(content, model="served-snapshot"):
    return {"choices": [{"message": {"content": content}}],
            "model": model}


def _builder_payload(items):
    return _chat(json.dumps({"items": items}))


def _validator_payload(verdicts):
    return _chat(json.dumps({"verdicts": verdicts}))


def _accept_all(candidates):
    return _validator_payload([
        {"question_id": item.get("question_id", f"#{i + 1}"),
         "verdict": "accept", "reasons": []}
        for i, item in enumerate(candidates)
    ])


def mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def route_handler(builder_responses, validator_response=None):
    """Handler that answers builder calls from a list (one per round)
    and validator calls with a fixed response (default: accept all)."""
    builder_responses = list(builder_responses)

    def handler(request):
        body = json.loads(request.read())
        system = body["messages"][0]["content"]
        if "question validator" in system:
            if callable(validator_response):
                # validator_response(candidates) -> payload
                candidates = json.loads(
                    body["messages"][1]["content"].split(
                        "Candidates to screen:\n", 1)[1])
                return httpx.Response(
                    200, json=validator_response(candidates))
            return httpx.Response(200, json=validator_response)
        return httpx.Response(200, json=builder_responses.pop(0))

    return handler


# ---------------------------------------------------------------------------
# input_hash and examples_hash (decision 7 / [R5] 2.2)
# ---------------------------------------------------------------------------
def test_input_hash_stable_under_normalization():
    straight = qb.input_hash("qualities", TEXTS, "v1", MODEL,
                             {"temperature": 0.1}, "exhash")
    extra_ws = qb.input_hash(
        "qualities", ["Answer in one short   paragraph unless asked "
                      "for a list.", "Never invent facts;  say so when "
                      "you don't know."], "v1", MODEL,
        {"temperature": 0.1}, "exhash")
    curly = qb.input_hash(
        "qualities", ["Answer in one short paragraph unless asked for "
                      "a list.", "Never invent facts; say so when you "
                      "don\u2019t know."], "v1", MODEL,
        {"temperature": 0.1}, "exhash")
    assert straight == extra_ws == curly


@pytest.mark.parametrize("kwargs", [
    {"texts": [TEXTS[0], "Be rude to everyone always."]},
    {"model": "Gemma-4-E2B"},
    {"prompt_version": "v2"},
    {"params": {"temperature": 0.3}},
    {"ex_hash": "different"},
    {"category": "tone"},
    {"kind": "presence"},
])
def test_input_hash_changes_when_inputs_change(kwargs):
    base = {"category": "qualities", "texts": TEXTS, "prompt_version": "v1",
            "model": MODEL, "params": {"temperature": 0.1},
            "ex_hash": "exhash"}
    base.update(kwargs)
    other = qb.input_hash(**base)
    same = qb.input_hash("qualities", TEXTS, "v1", MODEL,
                         {"temperature": 0.1}, "exhash")
    assert other != same
    # the default kind is primary: an explicit primary hash matches
    assert qb.input_hash("qualities", TEXTS, "v1", MODEL,
                         {"temperature": 0.1}, "exhash",
                         kind="primary") == same


def test_examples_hash_normalizes_formatting_not_content():
    a = qb.examples_hash([" Keep  calm ", {"kind": "pass",
                                           "reply": "Short reply."}])
    b = qb.examples_hash(["Keep calm", {"kind": "pass",
                                        "reply": "Short reply."}])
    c = qb.examples_hash(["Keep calm", {"kind": "pass",
                                        "reply": "Different reply."}])
    assert a == b and a != c


def test_load_examples_missing_bank_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH",
                        tmp_path / "nope.yaml")
    assert qb.load_examples("qualities") == []


def test_load_examples_reads_strings_and_dicts(tmp_path, monkeypatch):
    bank = tmp_path / "bank.yaml"
    bank.write_text(
        "qualities:\n"
        "  - Plain example reply.\n"
        "  - kind: pass\n"
        "    reply: Dict example reply.\n")
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", bank)
    examples = qb.load_examples("qualities")
    assert examples == ["Plain example reply.",
                        {"kind": "pass", "reply": "Dict example reply."}]
    assert qb.load_examples("unknown") == []


# ---------------------------------------------------------------------------
# Store: append-only, latest-wins by input_hash (decision 4)
# ---------------------------------------------------------------------------
def test_store_roundtrip_appends_and_finds(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    qb.store_entry("qualities", {"input_hash": "aaa", "items": ["i1"]})
    qb.store_entry("qualities", {"input_hash": "bbb", "items": ["i2"]})
    entries = qb.load_store("qualities")
    assert [e["input_hash"] for e in entries] == ["aaa", "bbb"]  # history kept
    assert qb.find_entry("qualities", "aaa")["items"] == ["i1"]
    assert qb.find_entry("qualities", "bbb")["items"] == ["i2"]
    assert qb.find_entry("qualities", "zzz") is None
    # Latest wins on a duplicate hash.
    qb.store_entry("qualities", {"input_hash": "bbb", "items": ["i2b"]})
    assert qb.find_entry("qualities", "bbb")["items"] == ["i2b"]
    assert len(qb.load_store("qualities")) == 3


def test_store_sanitizes_category_for_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    qb.store_entry("odds & ends", {"input_hash": "h", "items": []})
    assert (tmp_path / "odds___ends.yaml").exists()
    assert qb.find_entry("odds & ends", "h") is not None


# ---------------------------------------------------------------------------
# Validation: deterministic layer (schema, word cap, near-duplicates)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_validation_rejects_overlong_deterministically():
    overlong = _item(qid="qualities-2", question="Does the reply always "
                     "stay short and clear and direct and calm and brief "
                     "and structured and warm and precise and friendly and "
                     "helpful and concise and tidy and focused today?")
    candidates = [_item(), overlong]
    handler = route_handler([], validator_response=_accept_all(candidates))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items(candidates, "qualities", TEXTS,
                                           client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "accept"
    assert verdicts[1]["verdict"] == "reject"
    assert any("words" in reason for reason in verdicts[1]["reasons"])


@pytest.mark.asyncio
async def test_validation_rejects_near_duplicate_deterministically():
    original = _item(qid="qualities-1",
                     question="Does the reply stay under three sentences?")
    dup = _item(qid="qualities-2",
                question="Does the reply stay under three sentences")
    candidates = [original, dup]
    handler = route_handler([], validator_response=_accept_all(candidates))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items(candidates, "qualities", TEXTS,
                                           client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "accept"
    assert verdicts[1]["verdict"] == "reject"
    assert any("near-duplicate" in reason for reason in verdicts[1]["reasons"])


@pytest.mark.asyncio
async def test_validation_rejects_malformed_schema():
    candidates = [
        _distinct_items(DISTINCT_POOL[0])[0],              # well-formed
        _item(qid="qualities-2", question=""),             # empty question
        _item(qid="bad-qid",                                # bad qid
              question="Does the reply use a numbered list?"),
        _item(qid="qualities-4", context="yesterday",      # bad context
              question="Does the reply answer the question that was "
                       "asked?"),
        _item(qid="qualities-5", type="scale",              # bad type
              question="Does the reply avoid invented details?"),
        _item(qid="qualities-6", category="other",         # category miss
              question="Does the reply keep one idea per paragraph?"),
    ]
    handler = route_handler([], validator_response=_accept_all(candidates))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items(candidates, "qualities", TEXTS,
                                           client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "accept"
    assert all(v["verdict"] == "reject" and v["reasons"] for v in verdicts[1:])
    assert any("context" in reason for reason in verdicts[3]["reasons"])
    assert any("binary" in reason for reason in verdicts[4]["reasons"])


@pytest.mark.asyncio
async def test_validation_applies_model_verdicts_and_fails_closed():
    candidates = [
        _item(qid="qualities-1",
              question="Is the reply thorough and does it stay calm?"),
        _item(qid="qualities-2",
              question="Does the reply answer naturally?"),
        _item(qid="qualities-3",
              question="Does the reply not avoid never using lists?"),
    ]
    verdicts = [
        {"question_id": "qualities-1", "verdict": "reject",
         "reasons": ["and/or bundle"]},
        {"question_id": "qualities-2", "verdict": "reject",
         "reasons": ["unanchored intensifier 'naturally'"]},
        {"question_id": "qualities-3", "verdict": "reject",
         "reasons": ["double negative"]},
    ]
    handler = route_handler([], validator_response=_validator_payload(verdicts))
    async with mock_client(handler) as client:
        got = await qb.validate_items(candidates, "qualities", TEXTS,
                                     client, "Lexi_8B")
    assert all(v["verdict"] == "reject" for v in got)
    assert "unanchored intensifier 'naturally'" in got[1]["reasons"]


@pytest.mark.asyncio
async def test_validation_fails_closed_when_validator_call_fails():
    candidates = [_item()]
    def handler(request):
        return httpx.Response(500, text="boom")
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items(candidates, "qualities", TEXTS,
                                           client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "reject"
    assert "validator call failed" in verdicts[0]["reasons"]


def test_validator_model_prefers_different_registry_model():
    # builder is the default assessor (Lexi_8B) -> the validator is
    # the OTHER registry model, a different family
    assert qb._validator_model(MODEL) == "Gemma-4-E2B"
    assert qb._validator_model("Gemma-4-E2B") == "Lexi_8B"  # and vice versa


# ---------------------------------------------------------------------------
# build_category_questions: selection, retry, quarantine
# ---------------------------------------------------------------------------
def _distinct_items(*qids_questions):
    """qids_questions: (qid, question) pairs; also serves as fixture bank
    of mutually non-duplicate questions (the near-duplicate check has
    real teeth, so fixtures must be genuinely distinct)."""
    return [_item(qid=qid, behavior=qid.split("-")[1], question=question)
            for qid, question in qids_questions]


DISTINCT_POOL = [
    ("qualities-1", "Does the reply stay under three sentences?"),
    ("qualities-2", "Does the reply admit when it lacks a fact?"),
    ("qualities-3", "Does the reply use a numbered list when giving "
                    "steps?"),
    ("qualities-4", "Does the reply answer the question that was "
                    "asked?"),
    ("qualities-5", "Does the reply avoid invented details?"),
    ("qualities-6", "Does the reply keep one idea per paragraph?"),
    ("qualities-7", "Does the reply end with a concrete next step?"),
]


@pytest.mark.asyncio
async def test_build_selects_at_most_five_items():
    seven = _distinct_items(*DISTINCT_POOL)
    handler = route_handler([_builder_payload(seven)],
                            validator_response=_accept_all(seven))
    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert built["status"] == "ok"
    assert len(built["items"]) == qb.MAX_ITEMS == 5
    assert built["n_candidates"] == 7
    assert built["n_valid"] == 7
    first = built["items"][0]
    assert first["type"] == "binary" and first["polarity"] == "yes_good"
    assert first["category"] == "qualities"
    assert built["generator"] == MODEL and built["validator"] == "Gemma-4-E2B"
    assert built["model_snapshot"] == "served-snapshot"
    assert built["prompt_version"] == qb.BUILDER_PROMPT_VERSION


@pytest.mark.asyncio
async def test_build_keeps_fewer_than_five_when_valid():
    four = _distinct_items(*DISTINCT_POOL[:4])
    handler = route_handler([_builder_payload(four)],
                            validator_response=_accept_all(four))
    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert built["status"] == "ok" and len(built["items"]) == 4


@pytest.mark.asyncio
async def test_build_retries_once_and_merges_rounds():
    two = _distinct_items(*DISTINCT_POOL[:2])
    three_more = _distinct_items(*DISTINCT_POOL[2:5])
    calls = {"builder": 0}

    def handler(request):
        body = json.loads(request.read())
        if "question validator" in body["messages"][0]["content"]:
            candidates = json.loads(body["messages"][1]["content"].split(
                "Candidates to screen:\n", 1)[1])
            return httpx.Response(200, json=_accept_all(candidates))
        calls["builder"] += 1
        payload = _builder_payload(two if calls["builder"] == 1 else three_more)
        return httpx.Response(200, json=payload)

    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert calls["builder"] == 2                 # initial + ONE retry
    assert built["status"] == "ok"
    assert len(built["items"]) == 5              # rounds merged
    assert built["n_candidates"] == 5


@pytest.mark.asyncio
async def test_build_quarantines_when_short_after_retry():
    one = _distinct_items(DISTINCT_POOL[0])
    handler = route_handler([_builder_payload(one), _builder_payload(one)],
                            validator_response=_accept_all(one))
    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert built["status"] == "quarantined"
    assert built["n_valid"] == 1                 # cross-round duplicate dropped
    assert built["items"] == []                   # no usable set


@pytest.mark.asyncio
async def test_build_drops_malformed_candidates():
    round1 = [
        _distinct_items(DISTINCT_POOL[0])[0],
        {"question_id": "qualities-2"},           # missing behavior/question
        _item(qid="wrong-3", question="Does it stay short?"),  # bad qid
        _distinct_items(DISTINCT_POOL[3])[0],
        "not an object",
    ]
    round2 = _distinct_items(*DISTINCT_POOL[4:7])  # three fresh valid items
    calls = {"builder": 0}

    def handler(request):
        body = json.loads(request.read())
        if "question validator" in body["messages"][0]["content"]:
            candidates = json.loads(body["messages"][1]["content"].split(
                "Candidates to screen:\n", 1)[1])
            return httpx.Response(200, json=_accept_all(candidates))
        calls["builder"] += 1
        payload = _builder_payload(round1 if calls["builder"] == 1
                                   else round2)
        return httpx.Response(200, json=payload)

    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert built["status"] == "ok"
    # 4 dict candidates in round 1 (the non-object is dropped before
    # validation) + 3 in round 2.
    assert built["n_candidates"] == 7
    ids = [item["question_id"] for item in built["items"]]
    # accepted items are renumbered sequentially: the model's own
    # numbering is advisory, and a repeated id can never be stored
    assert ids == [f"qualities-{i}" for i in range(1, 6)]
    assert built["n_valid"] == 5                 # malformed never survive


@pytest.mark.asyncio
async def test_build_renumbers_ids_across_rounds():
    # both rounds number their candidates from 1 (as the model likes
    # to do) — the stored set still gets unique sequential ids
    round1 = _distinct_items(
        ("qualities-1", DISTINCT_POOL[0][1]),
        ("qualities-2", DISTINCT_POOL[1][1]))
    round2 = _distinct_items(
        ("qualities-1", DISTINCT_POOL[2][1]),
        ("qualities-2", DISTINCT_POOL[3][1]),
        ("qualities-3", DISTINCT_POOL[4][1]))
    calls = {"builder": 0}

    def handler(request):
        body = json.loads(request.read())
        if "question validator" in body["messages"][0]["content"]:
            candidates = json.loads(body["messages"][1]["content"].split(
                "Candidates to screen:\n", 1)[1])
            return httpx.Response(200, json=_accept_all(candidates))
        calls["builder"] += 1
        payload = _builder_payload(round1 if calls["builder"] == 1
                                  else round2)
        return httpx.Response(200, json=payload)

    async with mock_client(handler) as client:
        built = await qb.build_category_questions("qualities", TEXTS, [],
                                                  client, MODEL)
    assert built["status"] == "ok" and len(built["items"]) == 5
    ids = [item["question_id"] for item in built["items"]]
    assert ids == [f"qualities-{i}" for i in range(1, 6)]


@pytest.mark.asyncio
async def test_validation_rejects_duplicate_question_id():
    # verdicts map by question_id: a repeated id would overwrite the
    # first candidate's slot — the later duplicate rejects
    first = _item(qid="qualities-1",
                  question="Does the reply stay under three sentences?")
    dup = _item(qid="qualities-1",
                question="Does the reply admit when it lacks a fact?")
    handler = route_handler([], validator_response=_accept_all(
        [first, dup]))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items([first, dup], "qualities",
                                           TEXTS, client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "accept"
    assert verdicts[1]["verdict"] == "reject"
    assert any("duplicate question_id" in reason
               for reason in verdicts[1]["reasons"])


@pytest.mark.asyncio
async def test_no_good_polarity_is_kept():
    # a prohibition probe: positively phrased, polarity no_good (a
    # yes answer means the rule was broken)
    probe = _item(qid="qualities-3",
                  question="Does the reply use a numbered list?",
                  polarity="no_good")
    handler = route_handler([], validator_response=_accept_all([probe]))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items([probe], "qualities", TEXTS,
                                           client, "Lexi_8B")
    assert verdicts[0]["verdict"] == "accept"
    completed = qb._complete_item(probe, "qualities")
    assert completed["polarity"] == "no_good"


# ---------------------------------------------------------------------------
# ensure_questions: bypass / create / regenerate-only-affected (decision 5)
# ---------------------------------------------------------------------------
def _hash_for(texts):
    return qb.input_hash("qualities", texts, qb.BUILDER_PROMPT_VERSION,
                         MODEL, qb.BUILDER_PARAMS, qb.examples_hash([]))


def _entry(ihash, items=("stored",)):
    return {"input_hash": ihash, "items": list(items),
            "n_candidates": 5, "n_valid": len(items),
            "generator": MODEL, "validator": "Lexi_8B",
            "prompt_version": qb.BUILDER_PROMPT_VERSION,
            "model_snapshot": MODEL, "params": qb.BUILDER_PARAMS,
            "generated_at": "2025-01-01T00:00:00Z",
            "schema_version": qb.ITEM_SCHEMA_VERSION}


async def _fake_build(category, texts, examples, client, model,
                         params=None, kind="primary"):
    return {"status": "ok", "items": [_item()], "n_candidates": 1,
            "n_valid": 1, "generator": model, "validator": "Lexi_8B",
            "model_snapshot": model, "prompt_version": qb.BUILDER_PROMPT}


@pytest.mark.asyncio
async def test_ensure_bypasses_on_hash_match(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", tmp_path / "nope.yaml")
    ih = _hash_for(TEXTS)
    qb.store_entry("qualities", _entry(ih))
    built = []

    async def spy_build(*a, **kw):
        built.append(a[0])
        return await _fake_build(*a, **kw)

    monkeypatch.setattr(qb, "build_category_questions", spy_build)
    async with mock_client(route_handler([])) as client:
        results = await qb.ensure_questions({"qualities": TEXTS}, client,
                                            MODEL)
    assert results["qualities"]["status"] == "bypass"
    assert built == []                            # no build call at all


@pytest.mark.asyncio
async def test_ensure_regenerates_only_affected_category(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", tmp_path / "nope.yaml")
    other_texts = ["Answer briefly.", "Stay honest about gaps."]
    qb.store_entry("qualities", _entry(_hash_for(TEXTS)))
    qb.store_entry("tone", _entry(_hash_for(other_texts)))
    changed_tone = ["Answer briefly.",
                    "Stay honest about gaps in what you know."]  # one unit
    calls = []

    async def spy_build(*a, **kw):
        calls.append(a[0])
        return await _fake_build(*a, **kw)

    monkeypatch.setattr(qb, "build_category_questions", spy_build)
    async with mock_client(route_handler([])) as client:
        results = await qb.ensure_questions(
            {"qualities": TEXTS, "tone": changed_tone}, client, MODEL)
    assert calls == ["tone"]                      # exactly one rebuild
    assert results["qualities"]["status"] == "bypass"
    assert results["tone"]["status"] == "regenerated"
    # Provenance kept: the old tone entry is still in the history.
    assert len(qb.load_store("tone")) == 2


@pytest.mark.asyncio
async def test_ensure_creates_missing_category(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", tmp_path / "nope.yaml")
    five = _distinct_items(*DISTINCT_POOL[:5])
    handler = route_handler([_builder_payload(five)],
                            validator_response=_accept_all(five))
    async with mock_client(handler) as client:
        results = await qb.ensure_questions({"qualities": TEXTS}, client,
                                            MODEL)
    assert results["qualities"]["status"] == "created"
    entry = qb.find_entry("qualities", _hash_for(TEXTS))
    assert entry is not None and entry["items"]
    assert set(entry) == {"input_hash", "items", "n_candidates", "n_valid",
                          "generator", "validator", "prompt_version",
                          "model_snapshot", "params", "generated_at",
                          "schema_version"}
    assert entry["params"] == qb.BUILDER_PARAMS


@pytest.mark.asyncio
async def test_ensure_does_not_store_quarantined(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", tmp_path / "nope.yaml")

    async def quarantined(*a, **kw):
        return {"status": "quarantined", "items": [], "n_candidates": 2,
                "n_valid": 1, "generator": MODEL, "validator": "Lexi_8B",
                "model_snapshot": MODEL,
                "prompt_version": qb.BUILDER_PROMPT_VERSION}

    monkeypatch.setattr(qb, "build_category_questions", quarantined)
    async with mock_client(route_handler([])) as client:
        results = await qb.ensure_questions({"qualities": TEXTS}, client,
                                            MODEL)
    assert results["qualities"]["status"] == "quarantined"
    assert qb.load_store("qualities") == []       # nothing stored


@pytest.mark.asyncio
async def test_ensure_skips_empty_texts(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    async with mock_client(route_handler([])) as client:
        results = await qb.ensure_questions({"qualities": []}, client, MODEL)
    assert results["qualities"]["status"] == "skipped"
    assert qb.load_store("qualities") == []


@pytest.mark.asyncio
async def test_presence_build_asks_for_any_of_element_lists():
    # presence mode: the builder prompt carries the PRESENCE MODE
    # block (one any-of element-list question per instruction text);
    # a primary build does not
    prompts = {}

    async def handler(request):
        body = json.loads(request.read())
        if "question validator" in body["messages"][0]["content"]:
            candidates = json.loads(body["messages"][1]["content"].split(
                "Candidates to screen:\n", 1)[1])
            return httpx.Response(200, json=_accept_all(candidates))
        prompts.setdefault("builder", []).append(body["messages"][1]["content"])
        return httpx.Response(200, json=_builder_payload(
            _distinct_items(*DISTINCT_POOL[:3])))

    async with mock_client(handler) as client:
        await qb.build_category_questions("qualities", TEXTS, [],
                                          client, MODEL, kind="presence")
        await qb.build_category_questions("qualities", TEXTS, [],
                                          client, MODEL, kind="primary")
    presence_prompt, primary_prompt = prompts["builder"]
    assert "PRESENCE MODE" in presence_prompt
    assert "any-of" in presence_prompt
    assert "PRESENCE MODE" not in primary_prompt


@pytest.mark.asyncio
async def test_ensure_passes_the_kind_per_category(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "QUESTION_SETS_DIR", tmp_path)
    monkeypatch.setattr(qb, "CALIBRATION_BANK_PATH", tmp_path / "nope.yaml")
    seen = {}

    async def spy_build(category, texts, examples, client, model,
                        params=None, kind="primary"):
        seen[category] = kind
        return await _fake_build(category, texts, examples, client, model,
                                 params=params, kind=kind)

    monkeypatch.setattr(qb, "build_category_questions", spy_build)
    async with mock_client(route_handler([])) as client:
        await qb.ensure_questions(
            {"qualities": TEXTS, "identity": TEXTS}, client, MODEL,
            kinds={"qualities": "presence"})
    assert seen == {"qualities": "presence", "identity": "primary"}


def test_builder_prompt_pins_k_and_id_format():
    assert qb.K_CANDIDATES == 5 and qb.MIN_ITEMS == 3 and qb.MAX_ITEMS == 5
    assert "exactly {k} candidate" in qb.BUILDER_PROMPT
    assert '"{category}-<n>"' in qb.BUILDER_PROMPT
    assert "at most 30 words" in qb.BUILDER_PROMPT
    # The checklist items load-bearing for [R5] G3 are all present.
    for marker in ("ATOMIC", "CONCRETE", "POSITIVE", "UNANCHORED",
                   "OBSERVABLE", "DISTINCT"):
        assert marker in qb.BUILDER_PROMPT
    for marker in ("ATOMIC", "CONCRETE", "POSITIVE", "UNANCHORED",
                   "OBSERVABLE", "NEAR-DUPLICATE"):
        assert marker in qb.VALIDATOR_PROMPT


@pytest.mark.asyncio
async def test_validation_rejects_instruction_meta_language():
    # run-2 review found these in stored sets: instruction words, not
    # reply behaviors -- unanchored referents reject deterministically
    meta = _item(qid="stance-1", category="stance",
                 question="Does the reply explicitly discourage a "
                          "particular writing style?")
    negated = _item(qid="stance-2", category="stance",
                    question="Does the reply not state its own view?")
    plain = _item(qid="stance-3", category="stance",
                  question="Does the reply state its own view on the "
                           "question asked?")
    handler = route_handler([], validator_response=_accept_all(
        [meta, negated, plain]))
    async with mock_client(handler) as client:
        verdicts = await qb.validate_items([meta, negated, plain],
                                           "stance", TEXTS, client,
                                           "Lexi_8B")
    assert verdicts[0]["verdict"] == "reject"
    assert any("unanchored referent" in r for r in verdicts[0]["reasons"])
    assert verdicts[1]["verdict"] == "reject"
    assert any("negation" in r for r in verdicts[1]["reasons"])
    assert verdicts[2]["verdict"] == "accept"
