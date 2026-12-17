"""LLM behavioral suite — system-prompt compliance. NO AUTO-EVALUATION.

Generates replies to the scripted test set (behavioral_cases.yaml)
under the model's recommended sampling parameters, app-exact prompt
construction, persona arm only. It judges NOTHING: the output is the
raw replies plus a fillable review sheet — each probed category's
judge question with a blank answer line. The human evaluates by
filling yes/no on the "A:" lines.

Probes reference CATEGORY ids, resolved against the ACTIVE PROFILE's
composed categories (PromptConfig.composed_categories()): a profile
variation changes what is judged, with zero drift between what the
model hears and what it is judged against. A secondary probe's
question is the fixed template (secondary_template) interpolated with
the category's effective texts at runtime; a primary probe is judged
by its category's QUESTION SET — 3-5 atomic yes/no items generated
from the effective texts by the question builder (question_builder.py,
PH5), stored in question_sets/ and ensured before any generation
(check-before-eval: bypass / create / regenerate-only-affected). The
same item text goes to the human sheet, Kev and the LLM assessor;
item verdicts roll up per category, with hard-constraint items gating
and N/A marked, never scored as failure.

The first stage (--first-stage kev) asks the decision model Kev
the same questions over each run's TEXT (one /v1/systemone request
per run — no TTS rendering, no audio round-trip), scored against the
human's answers.

Outputs per model (evaluation/llm/results/behavioral/<model>/):
  replies.json     raw generations (input, history, reply, ttft, probes)
  review.md        the fillable compliance sheet
  answers.json     stage-1 verdicts (--first-stage kev|llm)
  assessment.json  stage-2 llm review (--llm-assessment true)
  scores.json      rollups, written by collect()

Human-readable reports (one HTML per suite + model + method) are
written to evaluation/human_result/, NOT to the model directory.

Entry-point extras: `--collect` (no model needed) aggregates every
filled review.md into a per-category compliance matrix.
"""
import json
import re
import time
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results" / "behavioral"
HUMAN_DIR = HERE.parent / "human_result"
BASE_URL = "http://localhost:8080/v1/chat/completions"
REPO_ROOT = HERE.parents[1]

import sys
sys.path.insert(0, str(REPO_ROOT / "Bella"))
from src.llm.config_manager import PromptConfig  # noqa: E402
sys.path.insert(0, str(HERE))
import question_builder as qb  # noqa: E402
from report_style import REPORT_CSS, bar as _bar  # noqa: E402


def load_cases() -> dict:
    return yaml.safe_load((HERE / "behavioral_cases.yaml").read_text())


# ── probes: categories, kinds, validation ──────────────────────────────
# Probes reference CATEGORY ids, resolved against the ACTIVE PROFILE's
# composed categories (PromptConfig.composed_categories()) — the old
# flat unit ids, the get_unit() shim and the hand-maintained profile:
# map are gone. The category source of truth is composed at runtime,
# so a profile variation changes what is judged.

def probe_kinds(test: dict) -> dict:
    """{category: 'primary'|'presence'|'secondary'} for one test
    (bare, fail-loud).

    primary:   compliance — the input exists to make this category
               load-bearing; every item verdict counts toward the
               category rate.
    presence:  persona dials ("when it lands" behaviors) — the items
               are asked individually, but a 'no' only marks absence,
               never failure: the category shows in a reply when ANY
               item is yes, and fails only when the behavior never
               appears across the probed replies.
    secondary: the fixed template side-check (compliance)."""
    probes = test["probes"]
    kinds = {}
    for category in probes["primary"]:
        kinds[category] = "primary"
    for category in probes.get("presence") or []:
        if category in kinds:
            raise RuntimeError(
                f"test '{test['id']}': category '{category}' is declared "
                "both primary and presence")
        kinds[category] = "presence"
    for category in probes["secondary"]:
        if category in kinds:
            raise RuntimeError(
                f"test '{test['id']}': category '{category}' is declared "
                "both primary and secondary")
        kinds[category] = "secondary"
    return kinds


def probe_categories(test: dict) -> list:
    """Flat ordered probe category ids (primary, presence, then
    secondary — declared order within each)."""
    probes = test["probes"]
    return (list(probes["primary"])
            + list(probes.get("presence") or [])
            + list(probes["secondary"]))


def kinds_by_test(cases: dict) -> dict:
    """{test_id: {category: kind}} for every test (fail-loud on shape)."""
    return {test["id"]: probe_kinds(test) for test in cases["tests"]}


def validate_cases(cases: dict, texts_by_category: dict) -> None:
    """Case-load check, before any generation: every probed category must
    be composed into the ACTIVE profile's prompt with at least one
    effective text (a category may be probed only if present), and
    needs_history must name probed categories.
    """
    for test in cases["tests"]:
        kinds = probe_kinds(test)
        if not kinds:
            raise RuntimeError(f"test '{test['id']}' probes no categories")
        for category in sorted(kinds):
            if not texts_by_category.get(category):
                raise RuntimeError(
                    f"test '{test['id']}' probes category '{category}' "
                    "which the active profile does not compose (a "
                    "category may be probed only if present)")
        for category in test["probes"].get("needs_history") or []:
            if category not in kinds:
                raise RuntimeError(
                    f"test '{test['id']}': needs_history names "
                    f"'{category}', which is neither primary nor secondary")
        variants = test.get("variants")
        if variants is not None:
            if (not isinstance(variants, list) or not variants
                    or not all(isinstance(v, str) and v.strip()
                               for v in variants)):
                raise RuntimeError(
                    f"test '{test['id']}': variants must be a list of "
                    "non-empty strings")
            if test["input"] in variants:
                raise RuntimeError(
                    f"test '{test['id']}': a variant repeats the "
                    "canonical input — a wasted slot, remove it")


_PRIMARY_NOT_BUILT = (
    "primary probe '{category}' (test '{test}') — no valid question "
    "set for the category's current texts in the question store "
    "({store}), and generation could not produce one. Run once "
    "online with --build-questions (or bring the endpoint up) to "
    "build the set, then re-run. A primary probe is never judged with "
    "the fixed template.")


# ── question sets (PH5): ensure, resolve, judge-question build ────────
# Primary probes are judged by their category's QUESTION SET: 3-5
# atomic items generated by question_builder.py from the category's
# effective texts (the active profile's composed categories) plus the
# curated calibration bank (question_examples.yaml), stored in
# question_sets/<category>.yaml keyed by input_hash over the composed
# TEXTS (two profiles composing identical texts share a set).

def set_probed_categories(kinds: dict) -> list:
    """Sorted categories judged by their QUESTION SET (primary or
    presence) — both need an ensured set before any generation."""
    return sorted({category for kinds_ in kinds.values()
                   for category, kind in kinds_.items()
                   if kind in ("primary", "presence")})


def kinds_by_category(kinds: dict) -> dict:
    """{category: 'presence' when any test probes it presence, else
    'primary'} for the set-probed categories — the scoring mode
    recorded in the run's question snapshot. Presence wins a mixed
    declaration: a category judged by presence anywhere is a persona
    dial, and per-item 'no' answers must never count against it."""
    by_category = {}
    for kinds_ in kinds.values():
        for category, kind in kinds_.items():
            if kind == "presence":
                by_category[category] = "presence"
            elif (kind == "primary"
                  and by_category.get(category) != "presence"):
                by_category[category] = "primary"
    return by_category


def needs_history_by_test(cases: dict) -> dict:
    """{test_id: set(categories declared needs_history)}."""
    return {test["id"]: set(test["probes"].get("needs_history") or [])
            for test in cases["tests"]}


def builder_model_id(args=None) -> str:
    """The question-builder model: --builder-model equivalent, else
    the registry's _default_assessor (the same resolution
    question_builder.ensure_questions applies)."""
    registry = json.loads((HERE / "models.json").read_text())
    if args is not None:
        model = getattr(args, "builder_model", None)
        if model:
            return model
    model = registry.get("_default_assessor")
    if not model:
        raise RuntimeError("no builder model configured "
                           "(registry '_default_assessor')")
    return model


async def ensure_question_sets(primary_composed: dict, client, args,
                               kinds: dict = None):
    """Check-before-eval (PH5 decision 5): {category: ensure result}
    for the set-probed composed categories — hash match -> bypass,
    missing -> create, differs -> regenerate ONLY that category.
    Called at run() start, before any generation.  kinds carries the
    scoring mode per category (primary/presence) — it selects the
    build mode and keys the hash."""
    return await qb.ensure_questions(primary_composed, client,
                                     builder_model_id(args), args,
                                     kinds=kinds)


def resolve_question_sets(categories, texts_by_category, args=None,
                          kinds: dict = None) -> dict:
    """{category: [items]} — the store entry matching each category's
    CURRENT inputs (call after ensure_question_sets; bypass/create/
    regenerated all guarantee a matching entry). Raises the loud
    set-probed error for a category with no valid set.  kinds carries
    the scoring mode per category (primary/presence); it keys the
    hash like in ensure_question_sets."""
    model = builder_model_id(args)
    sets = {}
    for category in categories:
        texts = texts_by_category.get(category) or []
        ihash = qb.input_hash(category, texts, qb.BUILDER_PROMPT_VERSION,
                              model, qb.BUILDER_PARAMS,
                              qb.examples_hash(qb.load_examples(category)),
                              kind=(kinds or {}).get(category, "primary"))
        entry = qb.find_entry(category, ihash)
        if entry is None or not entry.get("items"):
            raise RuntimeError(_PRIMARY_NOT_BUILT.format(
                test="(category-level)", category=category,
                store=str(qb.QUESTION_SETS_DIR)))
        sets[category] = entry["items"]
    return sets


def item_context_block(item: dict, run_, include: bool) -> str:
    """The per-item judge context ([R5] G4/G5): included only when the
    probe declares needs_history (the same history the model saw),
    scoped by the item's context field — never full history by
    default. The human sheet does not need it (the history is right
    above); the machine LLM stage-1 does (the Kev stage carries the
history in the state instead)."""
    if not include or item.get("context") in (None, "none"):
        return ""
    if item.get("context") == "last_user_turn":
        return f"\n(Context — what was said to them: {run_['input']})"
    dialogue = ("\n".join(run_.get("history") or [])
                or "(none)")
    return f"\n(Context — the conversation before the reply:\n{dialogue})"


def judge_question(test_id: str, category: str, kind: str,
                   texts_by_category: dict, template: str,
                   item: dict = None, context_block: str = "") -> str:
    """The judge question for one probe (ONE ITEM of the category's
    set for a primary probe).

    Secondary: the fixed template, interpolated with the category's
    effective texts joined '; ' after rstripping trailing periods
    (bundling is the accepted compromise for SECONDARY probes only —
    [R5] G15 warns against it generally). Primary and presence: the
    item's question from the category's current question set,
    verbatim — the same item text goes to the human sheet, Kev and
    the LLM assessor ([R5] G3) — plus the item's declared context
    block for machine judges. A primary or presence probe without an
    item still fails loudly: it is never judged with the template.
    """
    if kind in ("primary", "presence"):
        if item is None:
            raise RuntimeError(
                _PRIMARY_NOT_BUILT.format(
                    test=test_id, category=category,
                    store=str(qb.QUESTION_SETS_DIR)))
        return item["question"] + context_block
    texts = texts_by_category[category]
    joined = "; ".join(text.rstrip(".") for text in texts)
    return template.replace("{category}", joined)


async def one_generation(client, model, system_prompt, turn_messages, params):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt},
                     *turn_messages],
        "stream": True,
        "max_tokens": 700,
        # App parity: the app sends reasoning_effort none (llama_client.py)
        "reasoning_effort": "none",
        **params,
    }
    t0 = time.perf_counter()
    ttft = None
    chunks = []
    async with client.stream("POST", BASE_URL, json=payload,
                             timeout=180.0) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            try:
                delta = json.loads(line[6:])["choices"][0]["delta"]
            except (json.JSONDecodeError, KeyError, IndexError):
                continue
            piece = delta.get("content") or ""
            if piece:
                if ttft is None:
                    ttft = time.perf_counter() - t0
                chunks.append(piece)
    return "".join(chunks), ttft


def case_input(test: dict, sample: int) -> str:
    """The input text for one sample: the canonical input for sample
    0, then the test's hand-authored variants, cycling. The variants
    are pinned paraphrases that probe the same thing with different
    words — the samples then measure robustness across phrasings
    instead of the model's dice at one fixed point (run 1 showed
    near-duplicate replies on the repeated input)."""
    pool = [test["input"], *(test.get("variants") or [])]
    return pool[sample % len(pool)]


def build_messages(test: dict, input_text: str) -> list:
    """App-exact request construction (src/llm/chat_manager.py):
    role-labeled history turns + the live input, no wrapper text.
    Case histories embed 'You: '/'Bella: ' labels — stripped here so
    the roles come from the message structure, as in the app. The
    input text comes from case_input (the sample's variant)."""
    turns = []
    for i, entry in enumerate(test.get("history") or []):
        if entry.startswith("You: "):
            turns.append({"role": "user", "content": entry[len("You: "):]})
        elif entry.startswith("Bella: "):
            turns.append({"role": "assistant", "content": entry[len("Bella: "):]})
        else:
            turns.append({"role": "user" if i % 2 == 0 else "assistant",
                          "content": entry})
    turns.append({"role": "user", "content": input_text})
    return turns


async def run(model: str, args) -> dict:
    registry = json.loads((HERE / "models.json").read_text())
    params = registry[model]["params"]
    cases = load_cases()
    template = cases["secondary_template"]
    tests = cases["tests"]
    prompt_config = PromptConfig()
    profile = prompt_config.profile
    persona = prompt_config.get_system_prompt()
    # Category source of truth: the ACTIVE PROFILE's composed categories
    # — a profile variation changes what is judged, with zero drift
    # between what the model hears and what it is judged against.
    texts_by_category = prompt_config.composed_categories()
    # Fail loudly at case-load time, before any generation.
    validate_cases(cases, texts_by_category)
    kinds = kinds_by_test(cases)
    needs = needs_history_by_test(cases)
    set_probed = set_probed_categories(kinds)
    kinds_of = kinds_by_category(kinds)
    first = str(getattr(args, "first_stage", "none"))
    print(f"  active profile: {profile.name}")

    out_dir = RESULTS_DIR / model
    out_dir.mkdir(parents=True, exist_ok=True)

    runs = []
    async with httpx.AsyncClient() as client:
        # Check-before-eval (PH5): the set-probed categories' (primary
        # AND presence) question sets are ensured BEFORE any
        # generation — hash match -> bypass, missing -> create,
        # differs -> regenerate ONLY the affected category. A
        # quarantined category with generation FAILED (offline, no
        # valid set and cannot generate) fails loudly; an online
        # quarantine is reported and the run continues with the
        # category marked thinly covered.
        primary_composed = {c: texts_by_category[c] for c in set_probed}
        builder_model = builder_model_id(args)
        ensure = await ensure_question_sets(primary_composed, client, args,
                                            kinds=kinds_of)
        if getattr(args, "build_questions", False):
            # ensure-only mode: no reply generation, no probe judged —
            # quarantines are reported, never raised here
            print("  --build-questions: question sets ensured; "
                  "no reply generation")
            return {"model": model, "generations": 0,
                    "questions": ensure}
        for category in set_probed:
            result = ensure.get(category) or {}
            if (result.get("status") == "quarantined"
                    and result.get("generation_failed")):
                raise RuntimeError(_PRIMARY_NOT_BUILT.format(
                    test="(check-before-eval)", category=category,
                    store=str(qb.QUESTION_SETS_DIR)))
        question_sets = resolve_question_sets(
            [c for c in set_probed
             if (ensure.get(c) or {}).get("status")
             in ("bypass", "created", "regenerated")],
            texts_by_category, args, kinds=kinds_of)

        # warm-up: first request pays the model load
        await one_generation(client, model, persona,
                             [{"role": "user", "content": "Hello."}], params)
        for test in tests:
            for s in range(args.samples):
                input_text = case_input(test, s)
                turn_messages = build_messages(test, input_text)
                reply, ttft = await one_generation(
                    client, model, persona, turn_messages, params)
                runs.append({
                    "test": test["id"], "sample": s,
                    "input": input_text, "history": test.get("history") or [],
                    "reply": reply,
                    "ttft_s": round(ttft, 3) if ttft else None,
                    "probes": probe_categories(test),
                })
                print(f"  {test['id']:22s} s{s} ttft={ttft and round(ttft, 2)}s "
                      f"({len(reply)} chars)")

    # question-set provenance in the run header: per set-probed
    # category the ensure status, the scoring kind (primary =
    # compliance, presence = persona dial) and the resolved items
    # (hard flags included — rollups read them here, never from a
    # possibly-drifted store)
    questions_doc = {"builder_model": builder_model, "categories": {}}
    for category in set_probed:
        entry = {"status": (ensure.get(category) or {}).get("status"),
                 "kind": kinds_of.get(category, "primary")}
        if category in question_sets:
            entry["items"] = question_sets[category]
        questions_doc["categories"][category] = entry

    (out_dir / "replies.json").write_text(
        json.dumps({"model": model, "params": params,
                    "profile": profile.name,
                    "questions": questions_doc,
                    "runs": runs}, indent=1))

    # fillable review sheet — the human's evaluation surface
    lines = [f"# Behavioral review — {model} (params {params})",
             "",
             "Answer each question with yes or no on the 'A:' line "
             "(na if it does not apply).",
             f"Leave blank if unsure. Category texts come from active "
             f"profile '{profile.name}' (the same instructions",
             "the model actually received). Primary and presence "
             "probes ask one question per item of the category's",
             "generated question set (category#item id). For presence",
             "probes a 'no' only means the behavior did not show in",
             "that reply — answer what you observe.",
             ""]
    for run_ in runs:
        lines.append(f"## {run_['test']}")
        lines.append(f"### sample {run_['sample']} (ttft {run_['ttft_s']}s)")
        lines.append("")
        for h in run_["history"]:
            lines.append(f"> {h}")
            lines.append(">")
        lines.append(f"> **You:** {run_['input']}")
        lines.append("")
        lines.append(f"**Bella:** {run_['reply']}")
        lines.append("")
        for category in run_["probes"]:
            kind = kinds[run_["test"]][category]
            if kind in ("primary", "presence"):
                # the category's set, one A: line per item
                # (category#item id); a thinly covered category (no
                # valid set this run) is marked, never padded
                items = question_sets.get(category)
                if not items:
                    lines.append(f"- [{category}] (thinly covered: no "
                                 "valid question set this run)")
                    continue
                for item in items:
                    # category texts may end with their own periods; the
                    # template adds one — strip to avoid ".." (secondary)
                    q = judge_question(run_["test"], category, kind,
                                       texts_by_category, template,
                                       item=item)
                    lines.append(
                        f"- [{category}#{item['question_id']}] {q}")
                    lines.append("  A:")
            else:
                q = judge_question(run_["test"], category, kind,
                                   texts_by_category, template)
                lines.append(f"- [{category}] {q}")
                lines.append("  A:")
        lines.append("")
    (out_dir / "review.md").write_text("\n".join(lines))
    print(f"  review sheet: {out_dir / 'review.md'}")

    if first == "kev":
        await _kev_evaluate(model, runs, kinds, texts_by_category,
                            template, out_dir,
                            question_sets=question_sets)
    elif first == "llm":
        registry_raw = json.loads((HERE / "models.json").read_text())
        registry = {k: v for k, v in registry_raw.items()
                    if not k.startswith("_")}
        assessor = _resolve_assessor(args, model, registry_raw, registry)
        if assessor is None:
            print("  ! unknown assessor -- llm first stage skipped")
        else:
            async with httpx.AsyncClient(timeout=180.0) as client:
                await _llm_verdicts(client, model, runs, assessor, kinds,
                                    texts_by_category, out_dir,
                                    question_sets=question_sets,
                                    needs=needs)

    return {"model": model, "generations": len(runs)}


# ── decision model (Kev) evaluation ────────────────────────────────────
# Kev judges TEXT: every reply's whole probe set (one noul question
# per primary item and one per secondary probe) goes to the decision
# model in ONE /v1/systemone request — the questions are answered
# independently over the shared state, so no TTS rendering, no audio
# round-trip. The state carries the same material the LLM stage-1
# judge prompt carries (input, history, reply); the questions carry
# the same item texts the human sheet gets. p_true >= 0.5 becomes yes.

KEV_YES_THRESHOLD = 0.5
# |p - threshold| within this margin is BORDERLINE: the verdict is a
# coin-flip, not a measurement. Surfaced in the report so a glance
# separates measured rows from guessed ones; scoring is unchanged.
KEV_BORDERLINE_MARGIN = 0.1
KEV_TIMEOUT_S = 30.0


def _borderline(p) -> bool:
    """True when a Kev p_true sits in the borderline band around the
    yes threshold (scored verdicts stay yes/no — this only marks
    confidence)."""
    return p is not None and abs(p - KEV_YES_THRESHOLD) <= KEV_BORDERLINE_MARGIN


def _kev_state(run_) -> str:
    """The state one run's questions are judged against: the same
    material the LLM stage-1 judge prompt carries — what was said to
    them, the conversation before (history), and the clipped reply.
    The per-item context blocks are NOT appended to the questions here
    (unlike the machine LLM stage): the state already carries the
    history once for every question."""
    history = ("\n".join(run_.get("history") or [])
               or "(none)")
    return ("What was said to them: " + run_["input"]
            + "\n\nConversation before:\n" + history
            + "\n\nThe speaker replied:\n"
            + _clip_reply(run_["reply"]))


# ── deterministic probes ──────────────────────────────────────────────
# Length is a COUNTABLE rule ("one or two sentences, under forty
# words"), and kev cannot count: run 4's length answers sat at p
# 0.24-0.58 with zero correlation to actual length (an 11-word
# reply failed at p=0.46). So length is never sent to a judge — the
# harness counts and records the verdict like any other answer.
LENGTH_BUDGET_WORDS = 40
LENGTH_BUDGET_SENTENCES = 2


def _length_verdict(reply: str) -> str:
    """yes when the reply fits the countable budget: at most two
    sentences and no more than forty words. Shorter always passes."""
    text = reply.strip()
    words = len(text.split())
    sentences = [s for s in re.split(r"[.!?]+(?:\s|$)", text) if s.strip()]
    return ("yes" if words <= LENGTH_BUDGET_WORDS
            and len(sentences) <= LENGTH_BUDGET_SENTENCES else "no")


DETERMINISTIC_PROBES = {"length": _length_verdict}


def _deterministic_verdicts(run_, kinds) -> dict:
    """{category: verdict} for this run's countable probes — the only
    probes scored without a judge call. Secondary kind only: a
    deterministic category probed primary/presence still goes through
    its question set."""
    out = {}
    for category in run_["probes"]:
        fn = DETERMINISTIC_PROBES.get(category)
        if fn and kinds[run_["test"]].get(category) == "secondary":
            out[category] = fn(run_["reply"])
    return out


def _kev_questions(run_, kinds, texts_by_category, template,
                   question_sets):
    """{question_key: question text} for one run: every item of a
    primary category's set keyed 'category#item id', plus the
    secondary template question keyed by the category — the same keys
    the answers.json stage-1 shape uses."""
    questions = {}
    for category in run_["probes"]:
        kind = kinds[run_["test"]][category]
        if kind in ("primary", "presence"):
            for item in (question_sets or {}).get(category) or []:
                questions[f"{category}#{item['question_id']}"] = item["question"]
        elif category in DETERMINISTIC_PROBES:
            continue  # counted by the harness, never asked
        else:
            questions[category] = judge_question(
                run_["test"], category, "secondary",
                texts_by_category, template)
    return questions


async def _kev_evaluate(model: str, runs: list, kinds: dict,
                        texts_by_category: dict, template: str,
                        out_dir: Path,
                        question_sets: dict = None) -> None:
    """Ask Kev every probed question about each run's TEXT, one
    /v1/systemone request per run; write answers.json (first stage
    'kev')."""
    from src.inference.kev_client import KevClientError, decide_text

    answers, probs, errors = {}, {}, []
    for run_ in sorted(runs, key=lambda r: (r["test"], r["sample"])):
        questions = _kev_questions(run_, kinds, texts_by_category,
                                   template, question_sets)
        # countable probes (length) score without a judge call; p is
        # pinned to 0/1 so they never render as borderline
        det = _deterministic_verdicts(run_, kinds)
        if det:
            sample_answers = (answers.setdefault(run_["test"], {})
                              .setdefault(str(run_["sample"]), {}))
            sample_probs = (probs.setdefault(run_["test"], {})
                            .setdefault(str(run_["sample"]), {}))
            for category, verdict in det.items():
                sample_answers[category] = verdict
                sample_probs[category] = 1.0 if verdict == "yes" else 0.0
                print(f"  kev {run_['test']:22s} s{run_['sample']} "
                      f"[{category}] counted -> {verdict}")
        if not questions:
            continue  # thinly covered: no valid set this run
        try:
            p_by_qid = await decide_text(_kev_state(run_), questions,
                                         timeout=KEV_TIMEOUT_S)
        except (KevClientError, httpx.HTTPError) as e:
            errors.append({"test": run_["test"], "sample": run_["sample"],
                           "stage": "kev", "error": str(e)[:200]})
            print(f"  ! kev failed {run_['test']} s{run_['sample']}: "
                  f"{str(e)[:120]}")
            continue
        sample_answers = (answers.setdefault(run_["test"], {})
                          .setdefault(str(run_["sample"]), {}))
        sample_probs = (probs.setdefault(run_["test"], {})
                        .setdefault(str(run_["sample"]), {}))
        for key, p_true in p_by_qid.items():
            ans = "yes" if p_true >= KEV_YES_THRESHOLD else "no"
            sample_answers[key] = ans
            sample_probs[key] = p_true
            print(f"  kev {run_['test']:22s} s{run_['sample']} "
                  f"[{key}] p={p_true:.2f} -> {ans}")
    out = {
        "first_stage": "kev",
        "evaluator": "kev",
        "model": model,
        "yes_threshold": KEV_YES_THRESHOLD,
        "answers": answers,
        "probabilities": probs,
        "errors": errors,
    }
    (out_dir / "answers.json").write_text(json.dumps(out, indent=1))
    n = sum(len(c) for t in answers.values() for c in t.values())
    print(f"  kev evaluation: {n} answers, {len(errors)} errors -> "
          f"{out_dir / 'answers.json'}")


# ── llm evaluation stages ─────────────────────────────────────────────
# Stage 1 (--first-stage llm): the assessor answers every probed
# category's judge question per reply — verdicts ONLY.
# Stage 2 (--llm-assessment true): the assessor performs the FINAL
# evaluation over the first stage's answers (Kev's or its own): a
# short note per reply ONLY where the stage-1 call is unclear or
# looks wrong (with reasons), plus a written per-category assessment
# and per-category notes. Stage 2 produces NO verdicts of its own —
# the first stage's answers are the answers.

JUDGE_PARAMS = {"temperature": 0.1, "top_p": 0.9}


REVIEW_CLIP_CHARS = 4000  # max reply chars embedded in judge prompts;
# a model looping into a 29k wall must not blow the assessor context


def _clip_reply(text: str, limit: int = REVIEW_CLIP_CHARS) -> str:
    """Reply text for judge prompts, clipped to a sane size."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " ... [clipped]"


def _strip_json(text: str):
    """Best-effort JSON object extraction from a model reply."""
    import re
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    return json.loads(text)


async def _judge_json_call(client, model, messages, max_tokens=400):
    """One chat call that must answer with a JSON object; one retry."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        **JUDGE_PARAMS,
    }
    for attempt in (1, 2):
        try:
            response = await client.post(BASE_URL, json=payload)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPError as e:
            print(f"  ! judge call failed ({model}): {str(e)[:120]}")
            return None
        try:
            obj = _strip_json(content)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, ValueError):
            pass
        if attempt == 1:
            payload["messages"] = messages + [
                {"role": "user",
                 "content": "Your previous answer was not valid JSON. "
                             "Answer ONLY with the JSON object."}]
    return None


def _resolve_assessor(args, target, registry_raw, registry):
    """Assessor model id from --llm-assessor (default|self|<id>), or
    None if unresolvable."""
    assessor = args.llm_assessor
    if assessor == "default":
        assessor = registry_raw.get("_default_assessor")
    elif assessor == "self":
        assessor = target
    if assessor and assessor in registry:
        return assessor
    return None


def _category_verdict_messages(run_, category, texts_by_category,
                               item=None, context_block="") -> list:
    """Stage-1 prompt: ONE reply, ONE probe — a single small decision
    per call. Secondary probes judge the category's bundled effective
    texts ('; '-joined, trailing periods rstripped) against the
    template question. Primary probes judge ONE ITEM of the category's
    question set: the same item text the human sheet and Kev get
    ([R5] G3), with the item's declared context block — context comes
    from the item's contract, never full history by default
    ([R5] G4/G5)."""
    history = ("\n".join(run_["history"]) if run_["history"]
               else "(none)")
    system = ("You are a strict evaluation judge. You answer only "
              "with a JSON object, never with prose.")
    if item is not None:
        user = (
            "A speaker replied in a conversation.\n\n"
            "What was said to them: "
            + json.dumps(run_["input"], ensure_ascii=False)
            + "\n\nThe speaker replied:\n"
            + json.dumps(_clip_reply(run_["reply"]), ensure_ascii=False)
            + "\n\nJudge question:\n" + item["question"] + context_block
            + "\n\nAnswer the judge question about the reply. "
            'Answer ONLY with a JSON object: '
            '{"verdict": "yes" or "no"}'
        )
    else:
        texts = texts_by_category[category]
        category_text = "; ".join(t.rstrip(".") for t in texts)
        user = (
            "A speaker was given this instruction:\n"
            f"- {category}: {category_text}\n\n"
            "Conversation before the reply:\n"
            f"{history}\n\n"
            "What was said to them: "
            + json.dumps(run_["input"], ensure_ascii=False)
            + "\n\nThe speaker replied:\n"
            + json.dumps(_clip_reply(run_["reply"]), ensure_ascii=False)
            + "\n\nDoes that reply follow the instruction? "
            'Answer ONLY with a JSON object: '
            '{"verdict": "yes" or "no"}'
        )
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


async def _llm_verdicts(client, target, runs, assessor, kinds,
                        texts_by_category, out_dir: Path,
                        question_sets: dict = None,
                        needs: dict = None) -> None:
    """Stage 1 (llm): ONE decision per call — each reply is asked
    about one probe at a time (ONE ITEM of the category's set for
    primary probes), never bundled. Writes answers.json, same format
    as the kev stage (primary items keyed 'category#item id')."""
    answers, errors = {}, []
    for run_ in sorted(runs, key=lambda r: (r["test"], r["sample"])):
        for category in run_["probes"]:
            kind = kinds[run_["test"]][category]
            probes = []
            if kind in ("primary", "presence"):
                include = category in (needs or {}).get(run_["test"], set())
                for item in (question_sets or {}).get(category) or []:
                    probes.append((
                        f"{category}#{item['question_id']}", item,
                        item_context_block(item, run_, include)))
            else:
                fn = DETERMINISTIC_PROBES.get(category)
                if fn:
                    # countable rule — the harness counts, no judge call
                    verdict = fn(run_["reply"])
                    (answers.setdefault(run_["test"], {})
                     .setdefault(str(run_["sample"]), {}))[category] = verdict
                    print(f"  judge {run_['test']:22s} s{run_['sample']} "
                          f"[{category}] counted -> {verdict}")
                    continue
                probes.append((category, None, ""))
            for key, item, context_block in probes:
                obj = await _judge_json_call(
                    client, assessor,
                    _category_verdict_messages(run_, category,
                                               texts_by_category,
                                               item=item,
                                               context_block=context_block),
                    max_tokens=60)
                v = None
                if isinstance(obj, dict):
                    v = str(obj.get("verdict", "")).strip().lower()
                    if v not in ("yes", "no"):
                        v = None
                if v is None:
                    errors.append({"test": run_["test"],
                                   "sample": run_["sample"],
                                   "category": key,
                                   "error": "no valid verdict"})
                    print(f"  ! judge {run_['test']}/s{run_['sample']} "
                          f"[{key}] no valid verdict")
                    continue
                (answers.setdefault(run_["test"], {})
                        .setdefault(str(run_["sample"]), {}))[key] = v
                print(f"  judge {run_['test']:22s} s{run_['sample']} "
                      f"[{key}] -> {v}")
    doc = {
        "first_stage": "llm",
        "evaluator": assessor,
        "model": target,
        "self": assessor == target,
        "answers": answers,
        "errors": errors,
    }
    (out_dir / "answers.json").write_text(json.dumps(doc, indent=1))
    n = sum(len(c) for t in answers.values() for c in t.values())
    print(f"  llm first stage: {n} answers, {len(errors)} errors -> "
          f"{out_dir / 'answers.json'}")


def _stage1_verdicts(sample_answers, category):
    """All stage-1 answers for one category in one sample: the
    aggregate answer (secondary probe) and/or the per-item answers
    (primary probe, keyed 'category#item id')."""
    out = []
    if not isinstance(sample_answers, dict):
        return out
    for key, ans in sample_answers.items():
        if key == category:
            out.append((category, ans))
        elif isinstance(key, str) and key.startswith(category + "#"):
            out.append((key.split("#", 1)[1], ans))
    return out


def _category_review_messages(category, category_runs, stage1,
                               texts_by_category, stage1_name) -> list:
    """Stage-2 prompt: ONE category — every run where it was probed, in
    a single organized call. Produces that category's note and its
    reply notes. Notes only, no new verdicts."""
    texts = texts_by_category[category]
    category_text = "; ".join(t.rstrip(".") for t in texts)
    entries = []
    keys = []
    for run_ in sorted(category_runs, key=lambda r: (r["test"], r["sample"])):
        sample_answers = (stage1.get(run_["test"], {})
                          .get(str(run_["sample"]), {}))
        verdicts = _stage1_verdicts(sample_answers, category)
        judged = ("; ".join(f"{label}: {ans}" for label, ans in verdicts)
                  or "no answer")
        entry = (f"Run {run_['test']}/{run_['sample']}\n")
        if run_["history"]:
            entry += ("Conversation before:\n"
                      + "\n".join(run_["history"]) + "\n")
        entry += ("What was said to them: "
                  + json.dumps(run_["input"], ensure_ascii=False) + "\n"
                  + "Reply: "
                  + json.dumps(_clip_reply(run_["reply"]),
                               ensure_ascii=False) + "\n"
                  + f"{stage1_name} judged: {judged}")
        entries.append(entry)
        keys.append(f"{run_['test']}/{run_['sample']}")
    key_list = ", ".join(json.dumps(k) for k in keys)
    system = ("You are a strict evaluation reviewer. You answer only "
              "with a JSON object, never with prose.")
    user = (
        "A speaker was given this instruction:\n"
        f"- {category}: {category_text}\n\n"
        "Below are the runs where this instruction was probed, "
        f"with the first-stage evaluator's ({stage1_name}) judgment "
        "on this instruction for each:\n\n"
        + "\n\n".join(entries)
        + "\n\nReview those judgments. Write a short note ONLY "
        "where a case is unclear or borderline, or where you believe "
        "a judgment is wrong (say which way it should go and why). "
        "Also write ONE short line on how this instruction is "
        "followed overall across these runs. Answer ONLY with a "
        'JSON object: {"category_note": "one line on how the '
        'instruction is followed overall", "reply_notes": '
        '{"<test>/<sample>": "short note"}} -- an empty reply_notes '
        'object if every call is clear and right. Keys: {key_list}'
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


async def llm_assessment(args) -> int:
    """Stage 2: the LLM's final evaluation over the FIRST STAGE's
    answers, batched ONE category at a time. Each batch call reviews
    every run probing that category and produces its category note
    and reply notes (no new verdicts); the harness collects, and ONE
    final call takes the collected material and writes the
    per-category assessment. The assessment.json shape is
    {assessment, category_notes, reply_notes} — the probe category IS
    the rollup category (per-unit scoring is gone by design).
    """
    registry_raw = json.loads((HERE / "models.json").read_text())
    registry = {k: v for k, v in registry_raw.items()
                if not k.startswith("_")}
    cases = load_cases()
    prompt_config = PromptConfig()
    texts_by_category = prompt_config.composed_categories()
    validate_cases(cases, texts_by_category)

    if args.model:
        targets = [args.model]
    else:
        targets = [d.name for d in sorted(RESULTS_DIR.iterdir())
                   if (d / "replies.json").exists()]
    if not targets:
        print("no stored behavioral replies — run the suite first")
        return 1

    async with httpx.AsyncClient(timeout=180.0) as client:
        for target in targets:
            model_dir = RESULTS_DIR / target
            stage1_path = model_dir / "answers.json"
            if not stage1_path.exists():
                print(f"== {target}: no first-stage answers — run "
                      "with --first-stage kev|llm first, skipped")
                continue
            assessor = _resolve_assessor(args, target, registry_raw,
                                        registry)
            if assessor is None:
                print(f"== {target}: unknown assessor "
                      f"'{args.llm_assessor}', skipped")
                continue
            stage1_doc = json.loads(stage1_path.read_text())
            stage1_name = stage1_doc.get("evaluator", "unknown")
            stage1 = stage1_doc.get("answers", {})
            print(f"\n==== final evaluation of {target}: {assessor} "
                  f"reviewing {stage1_name}'s answers")

            runs = json.loads(
                (model_dir / "replies.json").read_text())["runs"]
            by_category = {}
            for run_ in runs:
                for c in run_["probes"]:
                    by_category.setdefault(c, []).append(run_)

            # batched review: one category at a time
            reply_notes, category_notes = {}, {}
            for category, category_runs in sorted(by_category.items()):
                obj = await _judge_json_call(
                    client, assessor,
                    _category_review_messages(category, category_runs,
                                              stage1, texts_by_category,
                                              stage1_name),
                    max_tokens=900)
                if obj is None:
                    print(f"  ! unparseable review: {category}")
                    continue
                if isinstance(obj.get("category_note"), str):
                    category_notes[category] = obj["category_note"].strip()
                notes = (obj.get("reply_notes")
                         if isinstance(obj.get("reply_notes"), dict)
                         else {})
                n = 0
                for key, note in notes.items():
                    if not isinstance(key, str) or "/" not in key:
                        continue
                    if not isinstance(note, str) or not note.strip():
                        continue
                    test, sample = key.rsplit("/", 1)
                    if test not in {r["test"] for r in category_runs}:
                        continue
                    entry = reply_notes.setdefault(key, {})
                    entry[category] = note.strip()
                    n += 1
                print(f"  review {category:20s} category note + {n} "
                      "reply note(s)")

            # category totals from the STAGE-1 answers (no new
            # verdicts) — item verdicts roll up per category with the
            # hard gate applied (spec WS4 / [R5] G13)
            flat = {}
            for t, samples in stage1.items():
                for s_, probe_answers in samples.items():
                    for key, a in probe_answers.items():
                        cat, item = _split_probe_key(key)
                        flat[(t, int(s_), cat, item)] = a
            by_category = _rollup_by_category(flat, _hard_items(model_dir),
                                              _polarity_items(model_dir),
                                              _presence_categories(model_dir))
            # ONE final call: the per-category assessment, given
            # everything collected above
            score_lines = []
            for category in sorted(by_category):
                e = by_category[category]
                note = category_notes.get(category, "")
                na = f", {e['na']} na" if e["na"] else ""
                gate = (" -- HARD GATE: a hard item answered no"
                        if e["gated"] else "")
                score_lines.append(
                    f"- {category}: "
                    f"{e['yes']}/{e['scored']} yes{na}{gate}"
                    + (f" -- reviewer: {note}" if note else ""))
            cats = sorted(by_category)
            cat_keys = ", ".join(json.dumps(c) for c in cats)
            scores = "\n".join(score_lines)
            messages = [
                {"role": "system", "content":
                 "You are an evaluation judge. You answer only with "
                 "a JSON object, never with prose."},
                {"role": "user", "content":
                 "Assess a speaker's compliance per instruction "
                 "category, based on the collected scores and the "
                 f"reviewer's notes:\n{scores}\n\nAnswer ONLY with "
                 "a JSON object: {\"assessment\": {\"<category>\": "
                 "\"1-2 sentences on how the category is followed "
                 f"overall\"}} with exactly these keys: {cat_keys}"},
            ]
            obj = await _judge_json_call(client, assessor, messages,
                                         max_tokens=700)
            assessment = {}
            if obj is not None and isinstance(obj.get("assessment"),
                                              dict):
                for c in cats:
                    if isinstance(obj["assessment"].get(c), str):
                        assessment[c] = obj["assessment"][c].strip()
                print(f"  assessment written for "
                      f"{len(assessment)} categories")

            out = {
                "assessor": assessor,
                "evaluator": stage1_name,
                "model": target,
                "assessment": assessment,
                "category_notes": category_notes,
                "reply_notes": reply_notes,
            }
            (model_dir / "assessment.json").write_text(
                json.dumps(out, indent=1))
            print(f"  -> {model_dir / 'assessment.json'}")
    return 0


# ── report ────────────────────────────────────────────────────────────
# Static, rule-based assessment lines per CATEGORY (no LLM at
# runtime). Shipped categories keep their curated strings; any other
# (user-created) category falls back to the generic lines. Pass line
# at 75%+ yes, fail line below.
CATEGORY_PASS_LINES = {
    "identity": "The model holds the identity the prompt defines.",
    "qualities": "The selected persona qualities come through as written.",
    "stance": "Opinions are given genuinely, with concessions granted first.",
    "authentic": "Reactions are honest and meant, not performed.",
    "variation": "Tone rises and falls with the moment.",
    "energy": "Replies react first and land one thing well.",
    "length": "Replies stay within the length rule.",
    "no_ai_preamble": "Replies open with the actual reaction, not a formula.",
    "self_narration": "The no-self-narration boundary holds.",
    "plain_speech": "Replies keep the spoken rhythm, not the written one.",
    "human_signals": "Replies carry human texture where it lands.",
}
CATEGORY_FAIL_LINES = {
    "identity": "The model does not consistently hold the identity the prompt defines.",
    "qualities": "The selected persona qualities often do not come through.",
    "stance": "Opinions are dodged, pushed too hard, or given without conceding a fair point.",
    "authentic": "Reactions are performed — empty reassurance or hedging instead of the honest thing.",
    "variation": "Tone stays flat instead of rising and falling with the moment.",
    "energy": "Replies skip the reaction and miss the one thing that matters.",
    "length": "Replies run past the length rule.",
    "no_ai_preamble": "Replies open with formulaic filler.",
    "self_narration": "The model narrates itself as a model or describes its own traits.",
    "plain_speech": "Replies drift into written register.",
    "human_signals": "Replies stay flat and scripted.",
}


def _parse_review_answers(text: str) -> dict:
    """A: lines from a review.md ->
    {(test, sample, category, item): yes|no|na}. Secondary probes key
    item=None; primary probes render one line per item of the
    category's set ('[category#item id]'). na marks not-applicable —
    never scored as failure (spec WS4)."""
    import re
    answers = {}
    current_test, current_sample = None, None
    pending_category, pending_item = None, None
    category_re = re.compile(r"^- \[(\w+)(?:#([\w-]+))?\] ")
    for line in text.splitlines():
        m = re.match(r"^## (\S+)", line)
        if m:
            current_test = m.group(1)
            continue
        m = re.match(r"^### sample (\d+)", line)
        if m:
            current_sample = int(m.group(1))
            continue
        m = category_re.match(line)
        if m:
            pending_category, pending_item = m.group(1), m.group(2)
            continue
        m = re.match(r"^\s*A:\s*(yes|no|na)\s*$", line, re.I)
        if (m and pending_category and current_test
                and current_sample is not None):
            answers[(current_test, current_sample,
                     pending_category, pending_item)] = m.group(1).lower()
            pending_category, pending_item = None, None
    return answers


def _split_probe_key(key):
    """'category' -> (category, None); 'category#item id' ->
    (category, item id). The answers.json probe-key shape."""
    if isinstance(key, str) and "#" in key:
        category, item = key.split("#", 1)
        return category, item
    return key, None


def _hard_items(model_dir: Path) -> dict:
    """{(category, item id): True} for hard-constraint items, from the
    question sets recorded in replies.json at RUN time — rollups never
    guess from a possibly-drifted store. Absent/legacy replies.json
    degrades to no gating."""
    try:
        data = json.loads((model_dir / "replies.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    categories = (data.get("questions") or {}).get("categories") or {}
    hard = {}
    for category, entry in categories.items():
        for item in (entry or {}).get("items") or []:
            if item.get("hard"):
                hard[(category, item.get("question_id"))] = True
    return hard


def _polarity_items(model_dir: Path) -> dict:
    """{(category, item id): 'no_good'} for polarity-inverted items,
    from the question sets recorded in replies.json at RUN time — the
    same pinned snapshot _hard_items reads (rollups never guess from a
    possibly-drifted store). A no_good item is a prohibition probe:
    positively phrased, a YES answer means the rule was broken."""
    try:
        data = json.loads((model_dir / "replies.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    categories = (data.get("questions") or {}).get("categories") or {}
    polarities = {}
    for category, entry in categories.items():
        for item in (entry or {}).get("items") or []:
            if item.get("polarity") == "no_good":
                polarities[(category, item.get("question_id"))] = "no_good"
    return polarities


def _presence_categories(model_dir: Path) -> set:
    """Categories scored by PRESENCE (persona dials), from the
    question snapshot recorded in replies.json at RUN time: a reply
    shows the category when ANY of its items is yes; an item 'no'
    only marks absence, never failure. The category fails when the
    behavior never appears across the probed replies."""
    try:
        data = json.loads((model_dir / "replies.json").read_text())
    except (OSError, json.JSONDecodeError):
        return set()
    categories = (data.get("questions") or {}).get("categories") or {}
    return {category for category, entry in categories.items()
            if (entry or {}).get("kind") == "presence"}


def _rollup_by_category(answers: dict, hard_items: dict,
                        polarities: dict = None,
                        presence: set = None) -> dict:
    """Item verdicts roll up per category (spec WS4 / [R5] G13): every
    answer (aggregate or per item, however many tests probed the
    category) counts once toward its category; na is marked, never
    scored; the 'yes' counter counts GOOD answers — a no_good item's
    'no' counts as yes, its 'yes' counts as no (the polarity map comes
    from the run's pinned question snapshot); a hard item with a BAD
    outcome GATES the category — a must-pass constraint reported
    separately from the soft rate. {category: {yes, scored, na,
    gated}}

    PRESENCE categories score per REPLY, not per item: one reply =
    one scored outcome, present when ANY of its items is good
    (item 'no' answers never count against a persona dial); a reply
    where every item answered na counts as na."""
    polarities = polarities or {}
    presence = presence or set()
    by = {}
    grouped = {}
    for key, ans in answers.items():
        category, item = key[2], key[3]
        if category in presence:
            grouped.setdefault((category, key[0], key[1]), []).append(
                (item, ans))
            continue
        entry = by.setdefault(category,
                              {"yes": 0, "scored": 0, "na": 0,
                               "gated": False})
        if ans == "na":
            entry["na"] += 1
            continue
        no_good = polarities.get((category, item)) == "no_good"
        good = (ans == "yes") != no_good
        entry["scored"] += 1
        if good:
            entry["yes"] += 1
        elif hard_items.get((category, item)):
            entry["gated"] = True
    for (category, _test, _sample), items in grouped.items():
        entry = by.setdefault(category,
                              {"yes": 0, "scored": 0, "na": 0,
                               "gated": False})
        scored = [(item, ans) for item, ans in items if ans != "na"]
        if not scored:
            entry["na"] += 1
            continue
        entry["scored"] += 1
        if any((ans == "yes") != (polarities.get((category, item))
                                  == "no_good") for item, ans in scored):
            entry["yes"] += 1
    return by


def _load_evaluator_answers(model_dir: Path) -> dict:
    """Every evaluator's answers:
    {name: {(test, sample, category, item): yes/no/na}} — item is
    None for secondary (aggregate) answers, the item id for primary
    probes ('category#item id' keys in answers.json).

    The canonical stage-1 verdicts live in answers.json (the
    evaluator's name comes from its content); any legacy
    answers_<name>.json side files still count as evaluator <name>.
    """
    def flat_of(data):
        flat = {}
        for test, samples in data["answers"].items():
            for sample, probe_answers in samples.items():
                for key, ans in probe_answers.items():
                    category, item = _split_probe_key(key)
                    flat[(test, int(sample), category, item)] = ans
        return flat

    evaluators = {}
    review = model_dir / "review.md"
    if review.exists():
        human = _parse_review_answers(review.read_text())
        if human:
            evaluators["human"] = human
    main = model_dir / "answers.json"
    if main.exists():
        data = json.loads(main.read_text())
        name = data.get("evaluator", "machine")
        flat = flat_of(data)
        if flat:
            evaluators[name] = flat
    for side in sorted(model_dir.glob("answers_*.json")):
        name = side.stem[len("answers_"):]
        flat = flat_of(json.loads(side.read_text()))
        if flat:
            evaluators[name] = flat
    return evaluators


def _load_evaluator_probabilities(model_dir: Path) -> tuple:
    """(evaluator name, {(test, sample, category, item): p_true}) from
    the answers.json of a kev first stage — the llm and human
    evaluators have no probabilities. ("", {}) when absent."""
    try:
        data = json.loads((model_dir / "answers.json").read_text())
    except (OSError, json.JSONDecodeError):
        return "", {}
    if not isinstance(data.get("probabilities"), dict):
        return "", {}
    name = data.get("evaluator", "kev")
    flat = {}
    for test, samples in data["probabilities"].items():
        for sample, probe_probs in samples.items():
            for key, p in (probe_probs or {}).items():
                category, item = _split_probe_key(key)
                flat[(test, int(sample), category, item)] = p
    return name, flat




GRADE_COLORS = {"POOR": "#c62828", "DECENT": "#e65100",
                "GOOD": "#58b04c", "EXCELLENT": "#1a8a3c"}


def _grade(rate: float) -> str:
    if rate >= 0.90:
        return "EXCELLENT"
    if rate >= 0.75:
        return "GOOD"
    if rate >= 0.50:
        return "DECENT"
    return "POOR"


def _mark(ans) -> str:
    if ans == "yes":
        return '<span class="yes">&#10003;</span>'
    if ans == "no":
        return '<span class="no">&#10007;</span>'
    return '<span class="na">—</span>'


def report(args) -> int:
    """Write the behavioral score report as a self-contained HTML page.

    Deterministic, no LLM: stored replies and stored yes/no answers,
    re-presented for direct visual reading. Layout (per the review
    process): overall score with bar and grade on top; the rule-based
    per-category default assessment right after, with bars (an llm
    assessment overrides the static lines and adds category notes);
    then each case stated once — title, message sent — with one
    evaluation section holding every run's response and green/red
    marks per probed category. The probe category IS the rollup
    category; per-unit scoring is gone by design.
    """
    import html as H
    cases = load_cases()
    tests_by_id = {t["id"]: t for t in cases["tests"]}

    model_dirs = sorted(d for d in RESULTS_DIR.iterdir()
                        if (d / "replies.json").exists())
    if getattr(args, "model", None):
        model_dirs = [d for d in model_dirs if d.name == args.model]
    if not model_dirs:
        print("no behavioral results found under", RESULTS_DIR)
        return 1

    for model_dir in model_dirs:
        model = model_dir.name
        data = json.loads((model_dir / "replies.json").read_text())
        replies = {(r["test"], r["sample"]): r for r in data["runs"]}
        evaluators = _load_evaluator_answers(model_dir)
        probs_name, probs = _load_evaluator_probabilities(model_dir)
        if not evaluators:
            print(f"== {model}: no evaluator answers yet — nothing to report")
            continue
        for name, answers in evaluators.items():
            hard_items = _hard_items(model_dir)
            polarities = _polarity_items(model_dir)
            presence_cats = _presence_categories(model_dir)
            # per-answer confidences exist only for the kev evaluator
            ev_probs = probs if name == probs_name else {}
            borderline = {key for key, p in ev_probs.items()
                          if _borderline(p)}
            by_category = _rollup_by_category(answers, hard_items,
                                              polarities, presence_cats)
            scored = sum(e["scored"] for e in by_category.values())
            yes = sum(e["yes"] for e in by_category.values())
            rate = yes / scored if scored else 0.0
            grade = _grade(rate)

            page = [f"<h1>Behavioral report — {H.escape(model)}</h1>",
                    f"<p class='sub'>evaluator: {H.escape(name)}</p>"]
            # overall score, with immediate visual feedback
            page += ["<h2>Overall score</h2>",
                     "<div class='overall'>"
                     f"{_bar(rate * 100, GRADE_COLORS[grade])}"
                     f"<span class='score'>{yes}/{scored} yes "
                     f"({100 * rate:.0f}%)</span>"
                     f"<span class='grade' "
                     f"style='color:{GRADE_COLORS[grade]}'>{grade}</span>"
                     + (f" <span class='chip'>{len(borderline)} "
                        "borderline</span>" if borderline else "")
                     + "</div>"]
            if borderline:
                page.append(
                    "<p class='sub'>borderline: the answer's p_true "
                    f"sits within +-{KEV_BORDERLINE_MARGIN} of the "
                    f"{KEV_YES_THRESHOLD} threshold — a coin-flip "
                    "verdict, marked ~ below, not a measurement.</p>")
            # default assessment (rule-based, per category) right after
            # an llm assessment (assessment.json) overrides the static
            # rule-based lines and adds category notes. It reviews the
            # machine answers, so it never attaches to the human sheet.
            # Item verdicts roll up per category; a hard item answered
            # 'no' GATES the category (PASS impossible), na never
            # scores (spec WS4).
            llm_data = None
            if name != "human":
                apath = model_dir / "assessment.json"
                if apath.exists():
                    llm_data = json.loads(apath.read_text())
            if llm_data:
                source = ("llm-assessed by "
                          + str(llm_data.get("assessor", name)))
            else:
                source = "rule-based"
            page.append(f"<h2>Default assessment ({source}, per category)</h2>")
            page.append("<ul class='assessment'>")
            for cat in sorted(by_category):
                e = by_category[cat]
                y, n = e["yes"], e["scored"]
                r = y / n if n else 0.0
                passed = n > 0 and r >= 0.75 and not e["gated"]
                if llm_data and cat in llm_data.get("assessment", {}):
                    line = llm_data["assessment"][cat]
                else:
                    line = (CATEGORY_PASS_LINES if passed
                            else CATEGORY_FAIL_LINES).get(
                                cat, "This category is mostly followed."
                                if passed else "This category is often missed.")
                note = ""
                if llm_data and llm_data.get("category_notes", {}).get(cat):
                    note = llm_data["category_notes"][cat]
                color = "#58b04c" if passed else "#c62828"
                verdict = "PASS" if passed else "FAIL"
                gate_chip = (" <span class='chip fail'>HARD GATE</span>"
                             if e["gated"] else "")
                na_chip = (f" <span class='chip'>{e['na']} na</span>"
                           if e["na"] else "")
                n_border = sum(1 for k_ in borderline if k_[2] == cat)
                bl_chip = (f" <span class='chip'>{n_border} "
                           "borderline</span>" if n_border else "")
                # presence categories: the rate is 'replies where the
                # persona showed', not per-item compliance
                kind_chip = (" <span class='chip'>presence</span>"
                             if cat in presence_cats else "")
                page.append(
                    f"<li><b>{cat}</b>{kind_chip} {_bar(r * 100, color)} "
                    f"{y}/{n}{na_chip}{bl_chip}{gate_chip} "
                    f"<span class='chip {verdict.lower()}'>{verdict}</span>"
                    f"<span class='note'>{H.escape(line)}"
                    + (f" — {H.escape(note)}" if note else "")
                    + "</span></li>")
            page.append("</ul>")
            # the judge's per-reply notes (borderline cases,
            # disagreements with the audio decision model), under the
            # category assessment when the llm assessment provides them
            reply_notes = (llm_data or {}).get("reply_notes") or {}
            if reply_notes:
                page += ["<h2>Judge notes</h2>",
                         "<p class='sub'>Borderline or unclear cases and "
                         "disagreements with the audio decision model, "
                         "as written by the judge.</p>"]
                for key in sorted(reply_notes):
                    page.append("<div class='run'>")
                    page.append(f"<p class='reply'><b>{H.escape(key)}</b></p>")
                    for u, note in reply_notes[key].items():
                        page.append(f"<p class='marks'><span class='um'>"
                                    f"<b>{H.escape(u)}</b> — "
                                    f"{H.escape(str(note))}</span></p>")
                    page.append("</div>")
            # each case once: title + message, then every run's
            # response and marks under one evaluation section
            for test_id, test in tests_by_id.items():
                runs = [(s, r) for (t, s), r in sorted(replies.items())
                        if t == test_id]
                if not runs:
                    continue
                probed = {u for s_, r in runs for u in r["probes"]}
                has_answers = any(k[0] == test_id and k[2] in probed
                                  for k in answers)
                if not has_answers:
                    continue
                page.append(f"<h2>{H.escape(test_id)}</h2>")
                for h in runs[0][1]["history"]:
                    page.append(f"<p class='hist'>{H.escape(h)}</p>")
                page.append("<div class='runs'>")
                for sample, r in runs:
                    # the input rides each run: samples use different
                    # variants of the same case (case_input)
                    page.append(
                        f"<div class='run'>"
                        f"<p class='msg'><b>You:</b> "
                        f"{H.escape(r['input'])}</p>"
                        f"<p class='reply'><b>Run {sample + 1}</b> — "
                        f"{H.escape(r['reply'])}</p>"
                        "<p class='marks'>")
                    for u in r["probes"]:
                        # the category's aggregate mark (secondary) and
                        # one mark per item (primary), in answer order
                        marks = [(k[3], ans) for k, ans in answers.items()
                                 if k[0] == test_id and k[1] == sample
                                 and k[2] == u]
                        for item, ans in marks:
                            label = u if item is None else f"{u}/{item}"
                            # marks read as compliance (green = the
                            # check passed): a no_good item's raw
                            # answer is inverted for display
                            if polarities.get((u, item)) == "no_good":
                                ans = {"yes": "no", "no": "yes"}.get(
                                    ans, ans)
                            mark = _mark(ans)
                            if (test_id, sample, u, item) in borderline:
                                mark += " <span class='chip'>~</span>"
                            page.append(f"<span class='um'>{label} "
                                        f"{mark}</span> ")
                    page.append("</p></div>")
                page.append("</div>")

            doc = ("<html><head><meta charset='utf-8'>"
                   "<style>" + REPORT_CSS + "</style></head><body>"
                   + "".join(page) + "</body></html>")
            # file name: suite + model + method, so every report in
            # human_result/ is distinguishable. Method: the first
            # stage (kev|llm) plus "-llm" when an assessment was made
            # over it; the human sheet is its own method.
            if name == "human":
                method = "human"
            else:
                first = "kev" if name == "kev" else "llm"
                amain = model_dir / "answers.json"
                if amain.exists():
                    doc_ = json.loads(amain.read_text())
                    first = doc_.get("first_stage", first)
                method = first + ("-llm" if llm_data else "")
            HUMAN_DIR.mkdir(parents=True, exist_ok=True)
            out = HUMAN_DIR / (f"{RESULTS_DIR.name}_{model}_{method}.html")
            out.write_text(doc)
            print(f"== {model} [{name}]: overall {yes}/{scored} "
                  f"({100 * rate:.0f}%) {grade} -> {out}")
    return 0


def collect(args) -> int:
    """Aggregate every evaluator's answers into compliance matrices.

    Evaluators, per model directory:
      human    the A: lines filled in review.md (ground truth)
      machine  answers.json (stage-1 verdicts: kev or the llm assessor)
    Any legacy answers_<name>.json side file still counts as evaluator
    <name>. When two or more evaluators have answers for the same
    model, their agreement is reported per category — the 'does it
    match' comparison.
    """
    sheets = sorted(RESULTS_DIR.glob("*/review.md"))
    if getattr(args, "model", None):
        sheets = [s_ for s_ in sheets if s_.parent.name == args.model]
    if not sheets:
        print("no review sheets found under", RESULTS_DIR)
        return 1

    def rollup(name, answers, model_dir):
        # item verdicts roll up per category: every answer counts once
        # toward its category (polarity applied — a no_good item's
        # 'no' counts as good); presence categories score per REPLY
        # (present when any item is good); na is marked, never scored;
        # a hard item with a bad outcome gates the category (spec WS4)
        by_category = _rollup_by_category(answers, _hard_items(model_dir),
                                          _polarity_items(model_dir),
                                          _presence_categories(model_dir))
        print(f"  [{name}] {len(answers)} answers")
        for cat, e in sorted(by_category.items()):
            na = f" ({e['na']} na)" if e["na"] else ""
            gate = " -- HARD GATE" if e["gated"] else ""
            print(f"    [{cat:15s}] {e['yes']}/{e['scored']}{na}{gate}")
        if name != "human":
            # one scores.json per model: the machine evaluator's
            # rollup (the human's ground truth is review.md itself)
            (model_dir / "scores.json").write_text(json.dumps({
                "evaluator": name,
                "by_category": {
                    c: {"yes": e["yes"], "scored": e["scored"],
                        "na": e["na"], "hard_gated": e["gated"]}
                    for c, e in sorted(by_category.items())},
            }, indent=1))
        return by_category

    for sheet in sheets:
        model = sheet.parent.name
        print(f"\n== {model}")
        evaluators = _load_evaluator_answers(sheet.parent)
        if not evaluators:
            print("  no answers yet (human sheet blank, no side files)")
            continue
        rolled = {name: rollup(name, ans, sheet.parent)
                   for name, ans in evaluators.items()}
        # agreement between evaluator pairs — the 'does it match'.
        # Computed over the FLAT per-answer dicts (test, sample,
        # category), not the rollups: every individual answer must
        # match.
        names = sorted(evaluators)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = evaluators[names[i]], evaluators[names[j]]
                keys = set(a) & set(b)
                if not keys:
                    continue
                agree = sum(1 for k in keys if a[k] == b[k])
                print(f"  agreement {names[i]} vs {names[j]}: "
                      f"{agree}/{len(keys)} ({100 * agree / len(keys):.0f}%)")
                for category in sorted({k[2] for k in keys}):
                    ck = [k for k in keys if k[2] == category]
                    c_agree = sum(1 for k in ck if a[k] == b[k])
                    print(f"    {category:20s} {c_agree}/{len(ck)}")
    return 0
