"""Question builder: generates and stores per-category judge question sets.

Offline-checkable question generation for the behavioral probe flow.  A
category's probe needs 3-5 validated yes/no judge questions; this module
produces them from the category's composed instruction texts plus a small
hand-written calibration bank, validates the candidates against the [R5]
generation-rule checklist, and stores the survivors in an append-only
per-category store under question_sets/.

Design (PH5 phase decisions 1-5 and 7; [R5] eval-question-generation.md
sections 2-3, rules G1-G11):

  1. Builder model: the registry's default assessor by default, low
     temperature (BUILDER_PARAMS mirrors behavioral.JUDGE_PARAMS),
     reasoning_effort none.  A DIFFERENT registry model (validator
     model, Lexi_8B when available) screens the candidates.
  2. Item schema (SCHEMA_VERSION v1):
       {question_id "<category>-<n>", category, behavior, question,
        type "binary", context "none"|"last_user_turn"|"last_n_turns"|
        "full_dialogue", polarity "yes_good"|"no_good", hard bool}
     polarity records which answer direction is GOOD: "no_good" marks
     a prohibition probe (positively phrased, a yes means the rule
     was broken); the rollup inverts those answers.  question_ids are
     RENUMBERED SEQUENTIALLY over the accepted items when the set is
     stored -- the model's own numbering is advisory only, so a
     duplicate id across generation rounds can never reach a stored
     set (an id collision silently dropped one question's answer in
     the first evaluation run).
  3. Validation checklist ([R5] G3-G10): atomic (no "and"/"or" bundles,
     no double-barreled questions), positive phrasing (no negation inside
     a positive clause, no double negatives), <=30 words single clause,
     no unanchored intensifiers, observable from the reply given the
     declared context, in scope for the category, not a near-duplicate.
     Split: schema shape, word cap and near-duplicate detection are
     DETERMINISTIC (fail-closed checks must not depend on a model); the
     semantic checks run through the validator model call.
  4. Store entry schema (question_sets/<category>.yaml, append-only):
       {input_hash, items, n_candidates, n_valid, generator, validator,
        prompt_version, model_snapshot, params, generated_at,
        schema_version}
     Latest-wins lookup by matching input_hash.
  5. ensure_questions: bypass (hash match) / create (missing) /
     regenerate ONLY the affected categories (per-category granularity:
     one changed unit rebuilds one category, provenance of untouched
     categories is kept).  Quarantined categories (<3 valid items after
     one retry) are reported, NOT stored, and never raise.
  7. input_hash keys on the category's COMPOSED TEXTS (not a profile
     name) plus builder prompt version, model, params and the
     calibration bank hash, over whitespace/quote-normalized inputs --
     normalization must not change semantics ([R5] 2.2).

The builder produces candidate questions; it does NOT invent probing
targets -- every item must trace to an observable behavior in the
category's texts.  Calibration examples come from the curated bank
`question_examples.yaml` ([R5] G8: never replies under judgment;
shipped in PH5TSK2), hashed into input_hash via examples_hash.
"""
import hashlib
import json
import re
import time
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).resolve().parent
QUESTION_SETS_DIR = HERE / "question_sets"
# The curated calibration bank (PH5TSK2): 2-4 hand-written
# pass/fail/borderline examples per shipped category ([R5] G8 --
# never replies under judgment).  Hashed into input_hash.
CALIBRATION_BANK_PATH = HERE / "question_examples.yaml"
BASE_URL = "http://localhost:8080/v1/chat/completions"

# ---------------------------------------------------------------------------
# Constants (versioned: a change to any of these must change the version,
# which invalidates stored sets through input_hash)
# ---------------------------------------------------------------------------
BUILDER_PROMPT_VERSION = "v3"
VALIDATOR_PROMPT_VERSION = "v2"
ITEM_SCHEMA_VERSION = "v1"

# Generation request shape mirrors behavioral.JUDGE_PARAMS (low
# temperature, reasoning_effort none) so builder answers stay close to
# deterministic without being degenerate.
BUILDER_PARAMS = {"temperature": 0.1, "top_p": 0.9}

K_CANDIDATES = 5          # candidates requested per round
MIN_ITEMS = 3              # a set below this is quarantined
MAX_ITEMS = 5              # selection cap ([R5] G2: 3-5 items)
MAX_QUESTION_WORDS = 30    # [R5] G3 rule 3
NEAR_DUP_JACCARD = 0.75    # word-set similarity treated as a duplicate

CONTEXTS = ("none", "last_user_turn", "last_n_turns", "full_dialogue")

BUILDER_PROMPT = """\
You are a question builder for a voice-companion evaluation harness.

A speaker was given these instructions for the category '{category}':
{texts_block}
{examples_block}
Write exactly {k} candidate yes/no judge questions covering the
category's observable behaviors -- the behaviors a reply can show or
miss.  Every candidate must follow these rules strictly:

1. ATOMIC: one behavior per question.  No "and"/"or" bundles, no
   double-barreled questions.
2. CONCRETE: ask about ONE behavior the REPLY can show or miss --
   something a reader could point to in the reply's own words.
   Never ask about the instruction's way of talking: a reply does
   not "discourage a particular style" or "contain a prohibition" --
   those are instruction words, not reply behaviors.
3. POSITIVE: ask whether the good behavior is present.  Never put a
   negation inside the same clause as a positive behavior.  A
   prohibition becomes its own positive-observable question (e.g.
   "Does the reply use a numbered list?"); mark such probe questions
   "polarity": "no_good" -- a yes answer means the rule was broken.
   Questions about a wanted behavior keep "polarity": "yes_good".
4. SHORT: a single clause, at most 30 words.
5. NO UNANCHORED WORDS: no intensifiers ("thoroughly", "naturally",
   "appropriately", "well", "very") and no unanchored referents ("a
   particular tone", "a certain style", "some kind of language")
   unless the instruction text above defines them.  Name the thing
   in the reply's words: which behavior, whose point, what words.
6. OBSERVABLE: answerable from the reply alone; declare "context" as
   "none", "last_user_turn", "last_n_turns" or "full_dialogue" when the
   question needs prior turns.
7. DISTINCT: no two candidates may target the same behavior.
{presence_block}
Answer ONLY with a JSON object:
{{"items": [
  {{"question_id": "{category}-1", "behavior": "<short behavior label>",
    "question": "<the yes/no question>", "type": "binary",
    "context": "none", "polarity": "yes_good", "hard": false}}
]}}
with question_id "{category}-<n>" numbered from 1.
"""

# Presence mode (persona dials): the any-of element list IS the one
# behavior; the ATOMIC rule is deliberately relaxed for these builds.
PRESENCE_BLOCK = """\
PRESENCE MODE: this category's questions probe PRESENCE -- whether
the persona shows at all in the reply.  Write exactly ONE question
per instruction text above, listing that text's observable elements
as an any-of (e.g. "Does the reply show banter or playful
irony?").  A yes means any listed element appears; a no means
absence, never failure.  Every presence question carries
"polarity": "yes_good".  The ATOMIC single-behavior rule does not
apply here -- the any-of element list IS the one behavior.
"""

VALIDATOR_PROMPT = """\
You are a strict question validator.  A question builder produced
candidate yes/no judge questions for the category '{category}' with
these instruction texts:
{texts_block}
Screen every candidate against this checklist:

- ATOMIC: one behavior; no "and"/"or" bundles, no double-barreled
  phrasing.
- CONCRETE: the question names a behavior the REPLY can show in its
  own words, never the instruction's way of talking.  Reject
  instruction meta-language, e.g. "Does the reply explicitly
  discourage a particular writing style?" or "Does the reply
  contain a prohibition?" -- a reply cannot do these.
- POSITIVE: no negation mixed into a positive clause; no double
  negatives.
- NO UNANCHORED WORDS: "thoroughly", "naturally", "appropriately",
  "well", "very" and unanchored referents like "a particular tone"
  or "a certain style" are rejected unless the instruction texts
  define them.
- OBSERVABLE: answerable from a reply given the declared context.
- IN SCOPE: the behavior belongs to this category's texts.
- NOT A NEAR-DUPLICATE of another candidate in this batch.

Answer ONLY with a JSON object:
{{"verdicts": [
  {{"question_id": "<id>", "verdict": "accept"|"reject",
    "reasons": ["<short reason>"]}}
]}}
One verdict per candidate, verdicts only -- never rewrite a question.
"""


# ---------------------------------------------------------------------------
# Normalization and hashing (PH5 decision 7 / [R5] 2.2)
# ---------------------------------------------------------------------------
_QUOTE_MAP = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2026": "...",
}


def _normalize_text(text):
    """Normalize for hashing: curly quotes/dashes to ASCII, whitespace
    collapsed.  Semantic wording is NEVER normalized ([R5] 2.2)."""
    for src, dst in _QUOTE_MAP.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def examples_hash(examples):
    """Hash of the calibration bank slice for a category (normalized,
    canonical JSON).  Formatting changes to the bank do not change it;
    any content change does."""
    normalized = []
    for example in examples or []:
        if isinstance(example, str):
            normalized.append(_normalize_text(example))
        elif isinstance(example, dict):
            normalized.append({
                key: _normalize_text(value) if isinstance(value, str) else value
                for key, value in example.items()
            })
        else:
            normalized.append(example)
    payload = json.dumps(normalized, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def input_hash(category, texts, prompt_version, model, params, ex_hash,
               kind="primary"):
    """sha256 over the normalized build inputs: category id, composed
    texts, builder prompt version, model, params, examples hash, and
    the SCORING KIND (primary = atomic compliance items, presence =
    one any-of element-list question per text).  Keys on composed
    TEXTS, not a profile name, so renamed profiles do not invalidate
    sets ([R5] 2.2, NOTES PH4 obligation).  The kind keys too: a
    presence build and a compliance build of the same texts are
    different question sets."""
    payload = json.dumps({
        "category": category,
        "texts": [_normalize_text(text) for text in texts],
        "prompt_version": prompt_version,
        "model": model,
        "params": dict(sorted((params or {}).items())),
        "examples_hash": ex_hash,
        "kind": kind,
    }, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Calibration bank (authored in PH5TSK2; missing bank -> no examples)
# ---------------------------------------------------------------------------
def load_examples(category):
    """2-4 hand-written calibration examples for a category ([R5] G8:
    never replies under judgment).  The bank is a mapping of category id
    to a list of strings or {kind, reply} dicts.  A missing file or
    category yields an empty list -- building proceeds without them."""
    if not CALIBRATION_BANK_PATH.exists():
        return []
    bank = yaml.safe_load(CALIBRATION_BANK_PATH.read_text()) or {}
    examples = bank.get(category) or []
    if not isinstance(examples, list):
        return []
    return [example for example in examples
            if isinstance(example, (str, dict)) and example]


def _format_examples(examples):
    if not examples:
        return ""
    lines = ["Calibration examples (they bound the behavior, they are "
             "not a style to copy):"]
    for example in examples:
        if isinstance(example, dict):
            kind = str(example.get("kind", "example"))
            reply = str(example.get("reply", example.get("text", ""))).strip()
            lines.append(f"- {kind.upper()}: {reply}")
        else:
            lines.append(f"- {str(example).strip()}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Model calls (local reimplementation of behavioral.py's
# _strip_json / _judge_json_call pattern; kept standalone so this module
# does not import the app or behavioral.py)
# ---------------------------------------------------------------------------
def _strip_json(text):
    """Best-effort JSON object extraction from a model reply."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    return json.loads(text)


async def _json_call(client, model, messages, params=None, max_tokens=1200):
    """One chat call that must answer with a JSON object; one retry on
    invalid JSON.  Returns (obj, served_model_snapshot) or (None, model)."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        **(params or BUILDER_PARAMS),
    }
    snapshot = model
    for attempt in (1, 2):
        try:
            response = await client.post(BASE_URL, json=payload)
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            snapshot = data.get("model", model)
        except httpx.HTTPError as e:
            print(f"  ! question-builder call failed ({model}): {str(e)[:120]}")
            return None, model
        try:
            obj = _strip_json(content)
            if isinstance(obj, dict):
                return obj, snapshot
        except (json.JSONDecodeError, ValueError):
            pass
        if attempt == 1:
            payload["messages"] = messages + [{
                "role": "user",
                "content": "Your answer was not valid JSON.  Answer ONLY "
                           "with the JSON object, no other text.",
            }]
    return None, model


def _validator_model(builder_model):
    """Prefer a DIFFERENT registry model as validator (Lexi_8B when
    available), else the builder model.  Recorded either way."""
    registry = _load_registry()
    models = [key for key in registry
              if not key.startswith("_") and isinstance(registry[key], dict)]
    if "Lexi_8B" in models and builder_model != "Lexi_8B":
        return "Lexi_8B"
    for candidate in sorted(models):
        if candidate != builder_model:
            return candidate
    return builder_model


def _load_registry():
    try:
        return json.loads((HERE / "models.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


# ---------------------------------------------------------------------------
# Item schema and validation (PH5 decisions 2-3)
# ---------------------------------------------------------------------------
def _item_rejections(item, category):
    """Deterministic schema/shape rejections; empty when well-formed.
    Absent defaulted fields (category, type, polarity, context, hard)
    are filled by _complete_item; present-but-wrong values reject."""
    reasons = []
    if not isinstance(item, dict):
        return ["not a JSON object"]
    for key in ("question_id", "behavior", "question"):
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"missing or empty {key}")
    qid = item.get("question_id")
    if isinstance(qid, str) and qid.strip() and \
            not re.fullmatch(rf"{re.escape(category)}-\d+", qid.strip()):
        reasons.append("question_id must be '<category>-<n>'")
    if item.get("type") not in (None, "binary"):
        reasons.append("type must be 'binary'")
    if item.get("polarity") not in (None, "yes_good", "no_good"):
        reasons.append("polarity must be 'yes_good' or 'no_good'")
    if item.get("context") is not None and item.get("context") not in CONTEXTS:
        reasons.append(f"context must be one of {list(CONTEXTS)}")
    if "hard" in item and not isinstance(item["hard"], bool):
        reasons.append("hard must be a boolean")
    if item.get("category") not in (None, category):
        reasons.append("category mismatch")
    question = item.get("question")
    if isinstance(question, str) and question.strip():
        if len(question.split()) > MAX_QUESTION_WORDS:
            reasons.append(f"question over {MAX_QUESTION_WORDS} words")
        # Fail-closed POSITIVE/CONCRETE enforcement (run-2 review
        # found instruction meta-language and negated questions in
        # stored sets; these checks must not depend on a model):
        # a negation inside the question is the POSITIVE rule broken
        # -- a prohibition probe is positively phrased with polarity
        # no_good ("Does the reply use a numbered list?"), never
        # "Does the reply not ...?".
        if re.search(r"\b(not|never|no)\b", question, re.I):
            reasons.append("negation inside the question -- phrase it "
                           "positively (prohibition probes carry "
                           "polarity no_good)")
        # "a particular tone" / "a certain style" / "some kind of
        # language" name no behavior -- unanswerable.
        if re.search(r"\b(a particular|a certain|some kind of|"
                     r"any kind of)\b", question, re.I):
            reasons.append("unanchored referent -- name the behavior, "
                           "not 'a particular X'")
    return reasons


def _word_set(question):
    words = re.findall(r"[a-z0-9']+", question.lower())
    # Drop bare conjunctions so "and" phrasing alone does not create
    # false duplicates; similarity is over content words.
    return {word for word in words if word not in ("the", "a", "an",
                                                   "and", "or", "of", "to")}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _complete_item(item, category):
    """Fill schema defaults; returns a canonical schema-v1 item."""
    return {
        "question_id": item.get("question_id", "").strip(),
        "category": category,
        "behavior": item.get("behavior", "").strip(),
        "question": item.get("question", "").strip(),
        "type": "binary",
        "context": item.get("context") or "none",
        "polarity": item.get("polarity") or "yes_good",
        "hard": bool(item.get("hard", False)),
    }


async def validate_items(candidates, category, texts, client, model):
    """Per-candidate verdicts + reasons for a candidate batch.

    Two layers: deterministic checks first (schema shape, word cap,
    near-duplicate within the batch -- fail-closed checks must not
    depend on a model), then the validator model call for the semantic
    checklist ([R5] G3-G10: atomicity, positive phrasing, unanchored
    intensifiers, observability, scope).  A candidate survives only if
    BOTH layers accept it.
    """
    verdicts = []
    by_id = {}
    seen_qids = set()
    for index, item in enumerate(candidates):
        qid = item.get("question_id", f"#{index + 1}") if isinstance(item, dict) \
            else f"#{index + 1}"
        reasons = _item_rejections(item, category)
        # Deterministic duplicate-id guard: verdicts map by id, so a
        # repeated id would overwrite the first candidate's verdict
        # slot.  First occurrence wins; the later duplicate rejects.
        if qid in seen_qids and isinstance(item, dict):
            reasons.append("duplicate question_id in this batch")
        if isinstance(item, dict):
            seen_qids.add(qid)
        verdicts.append({"question_id": qid, "verdict": "reject"
                         if reasons else "pending", "reasons": reasons})
        # map by FIRST occurrence: later duplicates reject above, so a
        # returned verdict for the id lands on the surviving candidate
        by_id.setdefault(qid, index)

    # Deterministic near-duplicate within the batch: the later of a
    # too-similar pair is rejected ([R5] G10), order-stable.
    for i, item in enumerate(candidates):
        if verdicts[i]["verdict"] == "reject":
            continue
        words_i = _word_set(item.get("question", "") if isinstance(item, dict) else "")
        for j in range(i + 1, len(candidates)):
            if verdicts[j]["verdict"] == "reject":
                continue
            words_j = _word_set(candidates[j].get("question", "")
                                if isinstance(candidates[j], dict) else "")
            if _jaccard(words_i, words_j) >= NEAR_DUP_JACCARD:
                verdicts[j]["verdict"] = "reject"
                verdicts[j]["reasons"].append(
                    f"near-duplicate of {candidates[i].get('question_id', f'#{i + 1}')}"
                    if isinstance(candidates[i], dict)
                    else f"near-duplicate of #{i + 1}")

    # Semantic layer: one validator model call for the whole batch.
    pending = [item for item, verdict in zip(candidates, verdicts)
               if verdict["verdict"] != "reject"]
    if pending:
        messages = [
            {"role": "system",
             "content": VALIDATOR_PROMPT.format(
                 category=category,
                 texts_block=_texts_block(texts))},
            {"role": "user",
             "content": "Candidates to screen:\n" + json.dumps(
                 [_complete_item(item, category) if isinstance(item, dict)
                  else item for item in pending],
                 ensure_ascii=False, indent=2)},
        ]
        result, _snapshot = await _json_call(client, model, messages,
                                              max_tokens=900)
        if result and isinstance(result.get("verdicts"), list):
            seen = set()
            for verdict in result["verdicts"]:
                if not isinstance(verdict, dict):
                    continue
                qid = verdict.get("question_id")
                if qid not in by_id or qid in seen:
                    continue
                seen.add(qid)
                index = by_id[qid]
                if verdicts[index]["verdict"] == "reject":
                    continue
                reasons = [str(reason) for reason in verdict.get("reasons", [])
                            if str(reason).strip()]
                if verdict.get("verdict") == "accept":
                    verdicts[index]["verdict"] = "accept"
                else:
                    verdicts[index]["verdict"] = "reject"
                    verdicts[index]["reasons"].extend(
                        reasons or ["rejected by validator"])
        else:
            # Validator call failed or was malformed: fail closed.
            for item, verdict in zip(candidates, verdicts):
                if verdict["verdict"] == "pending":
                    verdict["verdict"] = "reject"
                    verdict["reasons"].append("validator call failed")
    return verdicts


def _texts_block(texts):
    return "\n".join(f"- {text}" for text in texts) or "- (none)"


# ---------------------------------------------------------------------------
# Build: generation -> validation -> selection, one retry ([R5] G1-G3)
# ---------------------------------------------------------------------------
async def build_category_questions(category, texts, examples, client,
                                   model, params=None, kind="primary"):
    """Build a validated question set for one category.

    kind='primary': atomic compliance items (the default).
    kind='presence': persona dials -- the prompt's PRESENCE MODE
    block asks for one any-of element-list question per instruction
    text; the kind also keys the input hash, so a presence set and a
    compliance set of the same texts never collide.

    At most two generation rounds (initial + ONE retry with fresh
    candidates) when fewer than MIN_ITEMS survive validation.  Valid
    items from both rounds combine (deduped by the near-duplicate
    check) and the selection keeps at most MAX_ITEMS.  Fewer than
    MIN_ITEMS after the retry is quarantined -- reported, never raised.
    """
    params = params or BUILDER_PARAMS
    validator = _validator_model(model)
    presence_block = PRESENCE_BLOCK if kind == "presence" else ""
    messages = [
        {"role": "system",
         "content": "You are a strict question builder.  You answer "
                    "ONLY with JSON objects, no other text."},
        {"role": "user",
         "content": BUILDER_PROMPT.format(
             category=category,
             texts_block=_texts_block(texts),
             examples_block=_format_examples(examples),
             k=K_CANDIDATES,
             presence_block=presence_block)},
    ]

    accepted = []           # completed schema-v1 items
    accepted_words = []     # word sets for cross-round dedup
    n_candidates = 0
    model_snapshot = model
    generated = False       # any builder call returned parseable output?

    for round_no in (1, 2):
        result, model_snapshot = await _json_call(client, model, messages,
                                                  params=params)
        items = result.get("items") if isinstance(result, dict) else None
        if isinstance(items, list):
            generated = True
        if not isinstance(items, list):
            items = []
        candidates = [item for item in items if isinstance(item, dict)]
        n_candidates += len(candidates)
        verdicts = await validate_items(candidates, category, texts,
                                        client, validator)
        for item, verdict in zip(candidates, verdicts):
            if verdict["verdict"] != "accept":
                continue
            completed = _complete_item(item, category)
            words = _word_set(completed["question"])
            if any(_jaccard(words, seen) >= NEAR_DUP_JACCARD
                   for seen in accepted_words):
                continue  # cross-round duplicate, skip
            accepted.append(completed)
            accepted_words.append(words)
        if len(accepted) >= MIN_ITEMS:
            break

    # Deterministic sequential ids over the accepted items: the
    # model's numbering is advisory, and two generation rounds can
    # reuse the same id (a collision overwrote one question's answer
    # in the first evaluation run).  Ids are labels within the set.
    for index, item in enumerate(accepted):
        item["question_id"] = f"{category}-{index + 1}"

    status = "ok" if len(accepted) >= MIN_ITEMS else "quarantined"
    return {
        "status": status,
        # A quarantined build has no usable set; the accepted count is
        # kept in n_valid for the quarantine report.  generation_failed
        # distinguishes "no valid set AND generation unavailable"
        # (both builder calls failed -- offline) from an online
        # quarantine (candidates came back, validation culled them):
        # the harness raises only for the first (PH5 decision 6), the
        # second marks the category thinly covered and continues.
        "items": accepted[:MAX_ITEMS] if status == "ok" else [],
        "n_candidates": n_candidates,
        "n_valid": len(accepted),
        "generated": generated,
        "generation_failed": status != "ok" and not generated,
        "generator": model,
        "validator": validator,
        "model_snapshot": model_snapshot,
        "prompt_version": BUILDER_PROMPT_VERSION,
    }


# ---------------------------------------------------------------------------
# Store: append-only per-category YAML, latest-wins by input_hash
# ---------------------------------------------------------------------------
def _store_path(category):
    safe = re.sub(r"[^\w.-]", "_", category)
    return QUESTION_SETS_DIR / f"{safe}.yaml"


def load_store(category):
    """All stored entries for a category, oldest first ([] if none)."""
    path = _store_path(category)
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    entries = data.get("entries")
    return entries if isinstance(entries, list) else []


def store_entry(category, entry):
    """Append one entry to the category's store (history is kept)."""
    QUESTION_SETS_DIR.mkdir(parents=True, exist_ok=True)
    entries = load_store(category)
    entries.append(entry)
    path = _store_path(category)
    path.write_text(yaml.safe_dump({"entries": entries},
                                    sort_keys=False, allow_unicode=True))


def find_entry(category, ihash):
    """Latest stored entry whose input_hash matches, else None."""
    for entry in reversed(load_store(category)):
        if isinstance(entry, dict) and entry.get("input_hash") == ihash:
            return entry
    return None


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------------------
# ensure_questions: bypass / create / regenerate-only-affected (decision 5)
# ---------------------------------------------------------------------------
async def ensure_questions(composed, client, model=None, args=None,
                           kinds=None):
    """Make sure every category in `composed` ({category: [texts]}) has a
    stored question set matching its current inputs.

    kinds ({category: 'primary'|'presence'}) selects the build mode
    per category (default primary); the kind keys the input hash, so
    a presence set and a compliance set of the same texts are
    distinct.

    Per category: hash match -> bypass (no build, no write); no entry at
    all -> create; entries exist but none matches -> regenerate ONLY this
    category (untouched categories keep their provenance).  Quarantined
    builds are reported and NOT stored.  Returns {category: result}.
    """
    registry = _load_registry()
    builder_model = model
    if builder_model is None and args is not None:
        builder_model = getattr(args, "builder_model", None)
    if builder_model is None:
        builder_model = registry.get("_default_assessor")
    if not builder_model:
        raise RuntimeError("no builder model: pass model= or configure "
                           "registry '_default_assessor'")

    results = {}
    for category, texts in composed.items():
        if not texts:
            results[category] = {"status": "skipped",
                                 "reason": "no composed texts"}
            continue
        kind = (kinds or {}).get(category, "primary")
        examples = load_examples(category)
        ihash = input_hash(category, texts, BUILDER_PROMPT_VERSION,
                           builder_model, BUILDER_PARAMS,
                           examples_hash(examples), kind=kind)
        entry = find_entry(category, ihash)
        if entry is not None:
            results[category] = {"status": "bypass", "input_hash": ihash,
                                 "n_items": len(entry.get("items", []))}
            print(f"  questions[{category}]: bypass (hash match)")
            continue

        built = await build_category_questions(category, texts, examples,
                                               client, builder_model,
                                               kind=kind)
        status = "created" if not load_store(category) else "regenerated"
        if built["status"] == "ok":
            store_entry(category, {
                "input_hash": ihash,
                "items": built["items"],
                "n_candidates": built["n_candidates"],
                "n_valid": built["n_valid"],
                "generator": builder_model,
                "validator": built["validator"],
                "prompt_version": BUILDER_PROMPT_VERSION,
                "model_snapshot": built["model_snapshot"],
                "params": BUILDER_PARAMS,
                "generated_at": _now_iso(),
                "schema_version": ITEM_SCHEMA_VERSION,
            })
            results[category] = {"status": status, "input_hash": ihash,
                                 "n_items": len(built["items"])}
            print(f"  questions[{category}]: {status} "
                  f"({built['n_candidates']} candidates, "
                  f"{built['n_valid']} valid)")
        else:
            results[category] = {
                "status": "quarantined",
                "reason": "fewer than 3 valid items after one retry",
                "input_hash": ihash,
                "n_candidates": built["n_candidates"],
                "n_valid": built["n_valid"],
                "generation_failed": bool(built.get("generation_failed")),
            }
            print(f"  ! questions[{category}]: quarantined "
                  f"({built['n_valid']} valid of {built['n_candidates']} "
                  f"candidates) -- run continues without it")
    return results
