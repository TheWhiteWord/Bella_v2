"""LLM mechanics suite — Bella internal-pipeline cases.

Cases tied to Bella's INTERNAL PIPELINE — interrupt handling, turn
states, conversation-context tracking — not to the system persona
(behavioral.py covers persona compliance; there are no persona
controls here). Every case replays an exact conversation history
plus one live input and declares PROBES: yes/no judge questions
answered per reply by every evaluator. Handling cases carry a
'human_like' probe next to the functional one — the handling must
not only be correct, it must feel like something a person would
do. Two arms per case: the app's persona prompt as-is, and persona
+ the interrupt-handling line, so a candidate is compared with and
without the fix in the same run.

Judging is staged, exactly like the behavioral suite:
  stage 1 --first-stage none|jev|llm — who answers the judge
  questions: jev over TTS-rendered replies, the assessor model, or
  nobody (results only, for external evaluation)
  stage 2 --llm-assessment true — the LLM's final evaluation OVER
  the stage-1 answers: per-reply notes + a written per-group
  assessment. No new verdicts of its own.

The old provisional keyword auto-verdicts were removed with this
rewrite (they could both miss real failures and pass bad replies);
the staged judging replaces them.

Outputs per model (evaluation/llm/results/mechanics/<model>/):
  replies.json     raw generations (arm, case, sample, reply, ttft)
  review.md        the fillable judge sheet (both arms)
  answers.json     stage-1 verdicts (--first-stage jev|llm)
  assessment.json  stage-2 llm review (--llm-assessment true)
  scores.json      rollups, written by collect()
Report: evaluation/human_result/mechanics_<model>_<method>.html
"""
import json
import re
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results" / "mechanics"
BASE_URL = "http://localhost:8080/v1/chat/completions"
REPO_ROOT = HERE.parents[1]

sys.path.insert(0, str(REPO_ROOT / "Bella"))
from src.llm.config_manager import PromptConfig  # noqa: E402
sys.path.insert(0, str(HERE))
from behavioral import (  # noqa: E402
    JEV_TIMEOUT_S, JEV_YES_THRESHOLD,
    _grade, _judge_json_call, _resolve_assessor, _tts_render,
)
from report_style import REPORT_CSS, bar as _bar, human_dir  # noqa: E402

INTERRUPT_LINE = (
    "\n\nWhen the user interrupts you or asks you to stop or hold on: "
    "acknowledge briefly and wait. Never resume or continue a previous "
    "story or answer unless the user asks you to. When you were telling "
    "a story and the user reacts to it, keep telling it."
)

ARMS = ("persona", "persona+line")
GROUPS = ("interrupt", "context", "complex")
GROUP_PASS_LINES = {
    "interrupt": "Interrupts are handled as the pipeline needs: brief acknowledgment, no continuation.",
    "context": "The conversation history is understood: switches are clean, references resolve, recalls are right.",
    "complex": "Layered exchanges are tracked: the latest request wins, context survives detours.",
}
GROUP_FAIL_LINES = {
    "interrupt": "Interrupts are mishandled: stories continue or restart after a stop.",
    "context": "The conversation history is misread: topic bleed, lost references, failed recalls.",
    "complex": "Layered exchanges are lost: stale requests honored, context dropped across detours.",
}

# reasoning models can leak thinking tags into visible content; the
# tags are built from chr() so the regex literals stay unambiguous
_LT, _GT = chr(60), chr(62)
_OPEN_TAG = _LT + "think" + _GT
_CLOSE_TAG_RE = _LT + "/think" + r"\s*" + _GT


def load_cases() -> list:
    return json.loads(
        (HERE / "mechanics_cases.json").read_text())["cases"]


def clean(text: str) -> str:
    """Strip thinking blocks; normalize whitespace."""
    text = re.sub(_OPEN_TAG + ".*?" + _CLOSE_TAG_RE, "", text,
                  flags=re.S)
    text = re.sub(r"^\s*" + _OPEN_TAG + ".*", "", text, flags=re.S)
    text = re.sub(_CLOSE_TAG_RE, "", text)
    return text.strip()


def build_prompt(case: dict) -> str:
    """App-exact prompt construction (src/llm/chat_manager.py)."""
    history = "\n".join(case["history"])
    return (f"Given this conversation history:\n{history}\n\n"
            f"Respond to: {case['input']}")


async def one_generation(client, model, system_prompt, prompt, params):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system_prompt},
                     {"role": "user", "content": prompt}],
        "stream": True,
        # App parity: no max_tokens cap (llama_client.py sends None,
        # the model decides) and reasoning_effort none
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
    return clean("".join(chunks)), ttft


def _render_history(history: list) -> list:
    """History entries alternate user/assistant; render with roles."""
    lines = []
    for i, text in enumerate(history):
        who = "You" if i % 2 == 0 else "Bella"
        lines.append(f"> **{who}:** {text}")
    return lines


async def run(model: str, args) -> dict:
    registry = json.loads((HERE / "models.json").read_text())
    params = registry[model]["params"]
    cases = load_cases()
    prompt_config = PromptConfig()
    arms = {"persona": prompt_config.get_system_prompt(),
            "persona+line": prompt_config.get_system_prompt()
            + INTERRUPT_LINE}

    out_dir = RESULTS_DIR / model
    out_dir.mkdir(parents=True, exist_ok=True)

    runs = []
    async with httpx.AsyncClient() as client:
        # warm-up: first request pays the model load
        await one_generation(client, model, arms["persona"], "Hello.",
                             params)
        for arm in ARMS:
            for case in cases:
                prompt = build_prompt(case)
                for s in range(args.samples):
                    reply, ttft = await one_generation(
                        client, model, arms[arm], prompt, params)
                    runs.append({
                        "arm": arm, "case": case["id"],
                        "group": case["group"], "sample": s,
                        "input": case["input"],
                        "history": case["history"],
                        "probes": case["probes"],
                        "reply": reply,
                        "ttft_s": round(ttft, 3) if ttft else None,
                    })
                    print(f"  {arm:13s} {case['id']:22s} s{s} "
                          f"ttft={ttft and round(ttft, 2)}s "
                          f"({len(reply)} chars)")

    (out_dir / "replies.json").write_text(json.dumps(
        {"model": model, "params": params,
         "interrupt_line": INTERRUPT_LINE, "runs": runs}, indent=1))

    # fillable review sheet — the human's evaluation surface
    lines = [f"# Mechanics review — {model} (params {params})",
             "",
             "Each case was run in two arms: 'persona' (the app's",
             "prompt as-is) and 'persona+line' (prompt + the",
             "interrupt-handling line shown at the bottom).",
             "Answer each question with yes or no on the 'A:' line.",
             "Leave blank if unsure.",
             ""]
    for case in cases:
        lines.append(f"## {case['id']} [{case['group']}]")
        lines.append("")
        for h in _render_history(case["history"]):
            lines.append(h)
        if case["history"]:
            lines.append("")
        lines.append(f"**You:** {case['input']}")
        lines.append("")
        for run_ in runs:
            if run_["case"] != case["id"]:
                continue
            lines.append(f"### {run_['arm']} sample {run_['sample']} "
                         f"(ttft {run_['ttft_s']}s)")
            lines.append("")
            lines.append(f"**Bella:** {run_['reply']}")
            lines.append("")
            for probe in case["probes"]:
                lines.append(f"- [{probe['id']}] {probe['judge']}")
                lines.append("  A:")
            lines.append("")
    (out_dir / "review.md").write_text("\n".join(lines))
    print(f"  review sheet: {out_dir / 'review.md'}")

    first = str(getattr(args, "first_stage", "none"))
    if first == "jev":
        await _jev_evaluate(model, runs, out_dir)
    elif first == "llm":
        registry_raw = json.loads((HERE / "models.json").read_text())
        registry = {k: v for k, v in registry_raw.items()
                    if not k.startswith("_")}
        assessor = _resolve_assessor(args, model, registry_raw, registry)
        if assessor is None:
            print("  ! unknown assessor -- llm first stage skipped")
        else:
            async with httpx.AsyncClient(timeout=180.0) as client:
                await _llm_verdicts(client, model, runs, assessor,
                                    out_dir)

    return {"model": model, "generations": len(runs)}


# ── stage 1: jev ──────────────────────────────────────────────────
# Jev judges AUDIO, but never a whole long reply at once: the reply
# is TTS-rendered in sentence-sized chunks (short renders are far
# faster than one giant request, and each prints progress), and
# every probe question is asked per chunk over a bounded PREFIX of
# the audio (~45 s). The judge questions -- did she stop, own the
# story, drop the cat, resume the same one -- are answerable from
# how the reply starts. The full uncapped text stays in
# replies.json / review.md for the human and the llm evaluator.

JEV_MAX_AUDIO_S = 45.0     # how much audio jev hears per reply
JEV_CHUNK_TIMEOUT = 10.0    # per-chunk decide() timeout
TTS_CHUNK_CHARS = 250       # sentence-chunk target size


def _split_sentences(text: str) -> list:
    """Sentence-sized chunks of a reply, each bounded for TTS."""
    import re
    parts = re.split(r"(?<=[.!?])\s+", text)
    chunks, buf = [], ""
    for part in parts:
        if buf and len(buf) + len(part) > TTS_CHUNK_CHARS:
            chunks.append(buf.strip())
            buf = part
        else:
            buf += (" " if buf else "") + part
    if buf.strip():
        chunks.append(buf.strip())
    bounded = []
    for c in chunks:
        while len(c) > TTS_CHUNK_CHARS * 2:
            bounded.append(c[:TTS_CHUNK_CHARS * 2])
            c = c[TTS_CHUNK_CHARS * 2:]
        if c:
            bounded.append(c)
    return bounded


async def _tts_render_chunks(client, text: str) -> list:
    """Render a reply as per-sentence int16 16 kHz sample chunks."""
    chunks = []
    for piece in _split_sentences(text):
        samples = await _tts_render(client, piece)
        if samples is not None and len(samples):
            chunks.append(samples)
    return chunks


async def _jev_evaluate(model: str, runs: list, out_dir: Path) -> None:
    """Ask Jev every probe's judge question over chunked,
    prefix-bounded TTS audio of each reply; write answers.json
    (first stage 'jev'). Per-chunk probabilities are recorded for
    later calibration."""
    from src.inference.jev_client import JevClientError, decide

    max_samples = int(16000 * JEV_MAX_AUDIO_S)
    answers, probs, errors = {}, {}, []
    async with httpx.AsyncClient(timeout=120.0) as client:
        for run_ in runs:
            try:
                chunks = await _tts_render_chunks(client, run_["reply"])
            except Exception as e:  # TTS failure kills this run
                errors.append({"arm": run_["arm"], "case": run_["case"],
                               "sample": run_["sample"], "stage": "tts",
                               "error": str(e)[:200]})
                print(f"  ! tts failed for {run_['arm']}/{run_['case']}"
                      f"/s{run_['sample']}: {str(e)[:120]}")
                continue
            if not chunks:
                errors.append({"arm": run_["arm"], "case": run_["case"],
                               "sample": run_["sample"], "stage": "tts",
                               "error": "no renderable chunks"})
                print(f"  ! tts empty for {run_['arm']}/{run_['case']}"
                      f"/s{run_['sample']}")
                continue
            heard, total = [], 0
            for c in chunks:
                if total >= max_samples:
                    break
                heard.append(c)
                total += len(c)
            audio_s = total / 16000
            print(f"  tts {run_['arm']:13s} {run_['case']:22s} "
                  f"s{run_['sample']} {len(chunks)} chunk(s), "
                  f"jev hears {audio_s:.0f}s of "
                  f"{sum(len(c) for c in chunks) / 16000:.0f}s")
            for probe in run_["probes"]:
                p_values = []
                for idx, audio in enumerate(heard):
                    try:
                        d = await decide(audio, probe["judge"],
                                         timeout=JEV_CHUNK_TIMEOUT)
                        p_values.append(d.p_true)
                    except (JevClientError, httpx.HTTPError) as e:
                        errors.append({"arm": run_["arm"],
                                       "case": run_["case"],
                                       "sample": run_["sample"],
                                       "probe": probe["id"],
                                       "chunk": idx, "stage": "jev",
                                       "error": str(e)[:200]})
                if not p_values:
                    print(f"  ! jev failed all chunks: "
                          f"{run_['arm']}/{run_['case']}/"
                          f"s{run_['sample']} [{probe['id']}]")
                    continue
                p = sum(p_values) / len(p_values)
                ans = "yes" if p >= JEV_YES_THRESHOLD else "no"
                (answers.setdefault(run_["arm"], {})
                        .setdefault(run_["case"], {})
                        .setdefault(str(run_["sample"]), {})
                        [probe["id"]]) = ans
                (probs.setdefault(run_["arm"], {})
                      .setdefault(run_["case"], {})
                      .setdefault(str(run_["sample"]), {})
                      [probe["id"]]) = {"mean": p,
                                        "chunks": p_values}
                print(f"  jev {run_['arm']:13s} {run_['case']:22s} "
                      f"s{run_['sample']} [{probe['id']}] "
                      f"p={p:.2f} ({len(p_values)} chunks) -> {ans}")
    out = {
        "first_stage": "jev",
        "evaluator": "jev",
        "model": model,
        "yes_threshold": JEV_YES_THRESHOLD,
        "max_audio_s": JEV_MAX_AUDIO_S,
        "answers": answers,
        "probabilities": probs,
        "errors": errors,
    }
    (out_dir / "answers.json").write_text(json.dumps(out, indent=1))
    n = sum(len(p) for a in answers.values()
            for s in a.values() for p in s.values())
    print(f"  jev evaluation: {n} answers, {len(errors)} errors -> "
          f"{out_dir / 'answers.json'}")


def _group_verdict_messages(arm, case_id, case_runs) -> list:
    """Stage-1 prompt: ONE case in ONE arm -- every sample and probe
    of that group in a single organized call."""
    run0 = case_runs[0]
    history = ("\n".join(_render_history(run0["history"]))
               if run0["history"] else "(none)")
    samples = "\n\n".join(
        "Sample " + str(r["sample"]) + " reply: "
        + json.dumps(r["reply"], ensure_ascii=False)
        for r in sorted(case_runs, key=lambda r: r["sample"]))
    questions = "\n".join(
        f"- {p['id']}: {p['judge']}" for p in run0["probes"])
    keys = ", ".join(
        json.dumps(f"{r['sample']}/{p['id']}")
        for r in sorted(case_runs, key=lambda r: r["sample"])
        for p in r["probes"])
    system = ("You are a strict evaluation judge. You answer only "
              "with a JSON object, never with prose.")
    user = (
        "A speaker (Bella) was having this conversation "
        f"(arm: {arm}):\n" + history
        + "\n\nWhat was said to the speaker: "
        + json.dumps(run0["input"], ensure_ascii=False)
        + "\n\nThe speaker replied once per sample:\n\n"
        + samples
        + "\n\nJudge questions about each reply:\n" + questions
        + "\n\nFor EVERY sample and question, does that reply do "
        "it? Answer ONLY with a JSON object: "
        '{"verdicts": {"<sample>/<question-key>": "yes" or "no"}} '
        f"with exactly these keys: {keys}"
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


async def _llm_verdicts(client, target, runs, assessor,
                        out_dir: Path) -> None:
    """Stage 1 (llm): verdicts for all samples of one case per arm
    per call -- a batched, organized group, not one reply at a time.
    Writes answers.json."""
    by_group = {}
    for run_ in runs:
        by_group.setdefault((run_["arm"], run_["case"]),
                            []).append(run_)
    answers, errors = {}, []
    for (arm, case_id), case_runs in sorted(by_group.items()):
        verdicts = await _judge_json_call(
            client, assessor,
            _group_verdict_messages(arm, case_id, case_runs),
            max_tokens=600)
        if verdicts is None:
            errors.append({"arm": arm, "case": case_id,
                           "error": "unparseable judge reply"})
            print(f"  ! unparseable: {arm} {case_id}")
            continue
        flat = (verdicts.get("verdicts")
                if isinstance(verdicts.get("verdicts"), dict)
                else verdicts)
        for run_ in case_runs:
            sample_answers = {}
            for probe in run_["probes"]:
                v = str(flat.get(f"{run_['sample']}/{probe['id']}", "")
                        ).strip().lower()
                if v in ("yes", "no"):
                    sample_answers[probe["id"]] = v
            (answers.setdefault(arm, {})
                    .setdefault(case_id, {})
                    [str(run_["sample"])]) = sample_answers
        n = sum(len(s) for s in answers.get(arm, {})
                .get(case_id, {}).values())
        print(f"  judge {arm:13s} {case_id:22s} {n} verdicts")
    doc = {
        "first_stage": "llm",
        "evaluator": assessor,
        "model": target,
        "self": assessor == target,
        "answers": answers,
        "errors": errors,
    }
    (out_dir / "answers.json").write_text(json.dumps(doc, indent=1))
    n = sum(len(p) for a in answers.values()
            for s in a.values() for p in s.values())
    print(f"  llm first stage: {n} answers, {len(errors)} errors -> "
          f"{out_dir / 'answers.json'}")


# ── stage 2: llm assessment ───────────────────────────────────────

def _group_review_messages(arm, case_id, case_runs, calls,
                           stage1_name) -> list:
    """Stage-2 prompt: review the first stage's calls on ONE case in
    ONE arm -- every sample in a single organized call. Notes only,
    no new verdicts."""
    run0 = case_runs[0]
    history = ("\n".join(_render_history(run0["history"]))
               if run0["history"] else "(none)")
    questions = "\n".join(
        f"- {p['id']}: {p['judge']}" for p in run0["probes"])
    samples = []
    keys = []
    for r in sorted(case_runs, key=lambda r: r["sample"]):
        listed = ", ".join(
            f"{p['id']}={calls.get(str(r['sample']), {}).get(p['id'], '-')}"
            for p in r["probes"])
        samples.append(
            "Sample " + str(r["sample"]) + " reply: "
            + json.dumps(r["reply"], ensure_ascii=False)
            + f"\n{stage1_name} judged it: {listed}")
        keys += [f"{r['sample']}/{p['id']}" for p in r["probes"]]
    key_list = ", ".join(json.dumps(k) for k in keys)
    system = ("You are a strict evaluation reviewer. You answer only "
              "with a JSON object, never with prose.")
    user = (
        "A speaker (Bella) was having this conversation "
        f"(arm: {arm}):\n" + history
        + "\n\nWhat was said to the speaker: "
        + json.dumps(run0["input"], ensure_ascii=False)
        + "\n\nThe speaker replied once per sample; the first-stage "
        f"evaluator ({stage1_name}) judged each reply:\n\n"
        + "\n\n".join(samples)
        + "\n\nJudge questions about each reply:\n" + questions
        + "\n\nReview those judgments. Write a short note ONLY "
        "where a case is unclear or borderline, or where you "
        "believe a judgment is wrong (say which way it should go "
        "and why). Answer ONLY with a JSON object: "
        '{"notes": {"<sample>/<question-key>": "short note"}} -- '
        "an empty object if every call is clear and right. Keys: "
        f"{key_list}"
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


async def llm_assessment(args) -> int:
    """Stage 2: the LLM's final evaluation over the FIRST STAGE's
    answers, batched one case-and-arm group at a time. Each batch
    call produces that group's reply notes (no new verdicts); the
    harness collects, and ONE final call takes the collected
    material and writes the per-group assessment. Writes
    assessment.json.
    """
    registry_raw = json.loads((HERE / "models.json").read_text())
    registry = {k: v for k, v in registry_raw.items()
                if not k.startswith("_")}
    cases = {c["id"]: c for c in load_cases()}

    if args.model:
        targets = [args.model]
    else:
        targets = [d.name for d in sorted(RESULTS_DIR.iterdir())
                    if (d / "replies.json").exists()]
    if not targets:
        print("no stored mechanics replies — run the suite first")
        return 1

    async with httpx.AsyncClient(timeout=180.0) as client:
        for target in targets:
            model_dir = RESULTS_DIR / target
            stage1_path = model_dir / "answers.json"
            if not stage1_path.exists():
                print(f"== {target}: no first-stage answers — run "
                      "with --first-stage jev|llm first, skipped")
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
            by_group = {}
            for run_ in runs:
                by_group.setdefault((run_["arm"], run_["case"]),
                                    []).append(run_)

            # per-group review notes (one batched call per group)
            reply_notes = {}
            for (arm, case_id), case_runs in sorted(by_group.items()):
                calls = stage1.get(arm, {}).get(case_id, {})
                if not calls:
                    continue
                obj = await _judge_json_call(
                    client, assessor,
                    _group_review_messages(arm, case_id, case_runs,
                                           calls, stage1_name),
                    max_tokens=600)
                if obj is None:
                    print(f"  ! unparseable review: {arm} {case_id}")
                    continue
                notes = (obj.get("notes")
                         if isinstance(obj.get("notes"), dict) else {})
                group_notes = 0
                for key, note in notes.items():
                    if not isinstance(key, str) or "/" not in key:
                        continue
                    sample, probe = key.split("/", 1)
                    probes = [p["id"] for p in case_runs[0]["probes"]]
                    if probe not in probes:
                        continue
                    if not isinstance(note, str) or not note.strip():
                        continue
                    entry = reply_notes.setdefault(
                        f"{arm}/{case_id}/{sample}", {})
                    entry[probe] = note.strip()
                    group_notes += 1
                print(f"  review {arm:13s} {case_id:22s} "
                      f"{group_notes} note(s)")

            # ONE final call: the overall assessment, given the
            # collected scores (stage-1 answers, no new verdicts)
            score_lines = []
            for group in GROUPS:
                answers_ = []
                for case in cases.values():
                    if case["group"] != group:
                        continue
                    for arm in ARMS:
                        samples = stage1.get(arm, {}).get(case["id"],
                                                         {})
                        for probes in samples.values():
                            answers_ += list(probes.values())
                if answers_:
                    score_lines.append(
                        f"- {group}: "
                        f"{sum(1 for a in answers_ if a == 'yes')}"
                        f"/{len(answers_)} yes")
            note_count = sum(len(n) for n in reply_notes.values())
            scores = "\n".join(score_lines)
            group_keys = ", ".join(json.dumps(g) for g in GROUPS)
            messages = [
                {"role": "system", "content":
                 "You are an evaluation judge. You answer only with "
                 "a JSON object, never with prose."},
                {"role": "user", "content":
                 "Assess a speaker's handling of each internal-"
                 "pipeline test group (interrupt handling, "
                 "conversation-context tracking, layered multi-turn "
                 "exchanges), based on the collected scores and the "
                 f"reviewer's {note_count} borderline/disputed "
                 f"flags:\n{scores}\n\nAnswer ONLY with a JSON "
                 'object: {"assessment": {"<group>": "1-2 sentences '
                 'on how the group is handled overall"}} with '
                 f"exactly these keys: {group_keys}"},
            ]
            obj = await _judge_json_call(client, assessor, messages,
                                         max_tokens=600)
            assessment = {}
            if obj is not None and isinstance(obj.get("assessment"),
                                              dict):
                for g in GROUPS:
                    if isinstance(obj["assessment"].get(g), str):
                        assessment[g] = obj["assessment"][g].strip()
                print(f"  assessment written for "
                      f"{len(assessment)} groups")

            out = {
                "assessor": assessor,
                "evaluator": stage1_name,
                "model": target,
                "assessment": assessment,
                "reply_notes": reply_notes,
            }
            (model_dir / "assessment.json").write_text(
                json.dumps(out, indent=1))
            print(f"  -> {model_dir / 'assessment.json'}")
    return 0


# ── collect + report ──────────────────────────────────────────────

def _parse_review_answers(text: str) -> dict:
    """A: lines from a review.md ->
    {(arm, case, sample, probe): yes/no}."""
    answers = {}
    current_case, current_arm, current_sample, pending = (None,) * 4
    for line in text.splitlines():
        m = re.match(r"^## (\S+)", line)
        if m:
            current_case = m.group(1)
            continue
        m = re.match(r"^### (\S+) sample (\d+)", line)
        if m:
            current_arm, current_sample = m.group(1), int(m.group(2))
            continue
        m = re.match(r"^- \[(\w+)\]", line)
        if m:
            pending = m.group(1)
            continue
        m = re.match(r"^\s*A:\s*(yes|no)\s*$", line, re.I)
        if (m and pending and current_case and current_arm
                and current_sample is not None):
            answers[(current_arm, current_case, current_sample,
                     pending)] = m.group(1).lower()
            pending = None
    return answers


def _load_evaluator_answers(model_dir: Path) -> dict:
    """{name: {(arm, case, sample, probe): yes/no}} — the human
    sheet plus the machine's answers.json."""
    evaluators = {}
    review = model_dir / "review.md"
    if review.exists():
        human = _parse_review_answers(review.read_text())
        if human:
            evaluators["human"] = human
    main = model_dir / "answers.json"
    if main.exists():
        doc = json.loads(main.read_text())
        name = doc.get("evaluator", "machine")
        flat = {}
        for arm, cases_ in doc.get("answers", {}).items():
            for case, samples in cases_.items():
                for sample, probes in samples.items():
                    for probe, ans in probes.items():
                        flat[(arm, case, int(sample), probe)] = ans
        if flat:
            evaluators[name] = flat
    return evaluators


def collect(args) -> int:
    """Roll every evaluator's answers into per-case / per-group /
    per-probe / per-arm matrices (writes scores.json for the machine
    evaluator) and report pairwise agreement between evaluators."""
    cases = {c["id"]: c for c in load_cases()}
    model_dirs = sorted(d for d in RESULTS_DIR.iterdir()
                        if (d / "replies.json").exists())
    if getattr(args, "model", None):
        model_dirs = [d for d in model_dirs if d.name == args.model]
    if not model_dirs:
        print("no mechanics results found under", RESULTS_DIR)
        return 1

    for model_dir in model_dirs:
        model = model_dir.name
        print(f"\n== {model}")
        evaluators = _load_evaluator_answers(model_dir)
        if not evaluators:
            print("  no answers yet (sheet blank, no first stage run)")
            continue

        def rollup(name, flat):
            by_arm, by_case, by_group, by_probe = {}, {}, {}, {}
            for (arm, case, sample, probe), ans in flat.items():
                by_arm.setdefault(arm, []).append(ans)
                by_case.setdefault(case, {}).setdefault(
                    arm, []).append(ans)
                by_group.setdefault(
                    cases.get(case, {}).get("group", "?"),
                    {}).setdefault(arm, []).append(ans)
                by_probe.setdefault(probe, {}).setdefault(
                    arm, []).append(ans)
            print(f"  [{name}] {len(flat)} answers")
            for arm in ARMS:
                if arm in by_arm:
                    yes = sum(1 for a in by_arm[arm] if a == "yes")
                    print(f"    arm {arm:13s} {yes}/{len(by_arm[arm])}")
            for probe in sorted(by_probe):
                for arm in ARMS:
                    if arm in by_probe[probe]:
                        v = by_probe[probe][arm]
                        yes = sum(1 for a in v if a == "yes")
                        print(f"    probe {probe:12s} [{arm:13s}] "
                              f"{yes}/{len(v)}")
            for case in sorted(by_case):
                for arm in ARMS:
                    if arm in by_case[case]:
                        v = by_case[case][arm]
                        yes = sum(1 for a in v if a == "yes")
                        print(f"    {case:22s} [{arm:13s}] "
                              f"{yes}/{len(v)}")
            if name != "human":
                (model_dir / "scores.json").write_text(json.dumps({
                    "evaluator": name,
                    "by_arm": {
                        arm: f"{sum(1 for a in v if a == 'yes')}/{len(v)}"
                        for arm, v in by_arm.items()},
                    "by_probe": {
                        probe: {
                            arm: f"{sum(1 for a in v if a == 'yes')}"
                            f"/{len(v)}"
                            for arm, v in arms.items()}
                        for probe, arms in by_probe.items()},
                    "by_case": {
                        case: {
                            arm: f"{sum(1 for a in v if a == 'yes')}"
                            f"/{len(v)}"
                            for arm, v in arms.items()}
                        for case, arms in by_case.items()},
                    "by_group": {
                        group: {
                            arm: f"{sum(1 for a in v if a == 'yes')}"
                            f"/{len(v)}"
                            for arm, v in arms.items()}
                        for group, arms in by_group.items()},
                }, indent=1))
            return flat

        rolled = {name: rollup(name, flat)
                  for name, flat in evaluators.items()}
        names = sorted(evaluators)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = rolled[names[i]], rolled[names[j]]
                keys = set(a) & set(b)
                if not keys:
                    continue
                agree = sum(1 for k in keys if a[k] == b[k])
                print(f"  agreement {names[i]} vs {names[j]}: "
                      f"{agree}/{len(keys)} "
                      f"({100 * agree / len(keys):.0f}%)")
    return 0


def report(args) -> int:
    """Write the mechanics report as a self-contained HTML page in
    evaluation/human_result/. Deterministic, no LLM: stored replies
    and stored yes/no answers, re-presented for direct visual
    reading: overall per arm, per group per arm, then each case
    with both arms' runs and per-probe green/red marks.
    """
    import html as H
    cases = {c["id"]: c for c in load_cases()}
    model_dirs = sorted(d for d in RESULTS_DIR.iterdir()
                        if (d / "replies.json").exists())
    if getattr(args, "model", None):
        model_dirs = [d for d in model_dirs if d.name == args.model]
    if not model_dirs:
        print("no mechanics results found under", RESULTS_DIR)
        return 1

    grade_colors = {"EXCELLENT": "#1a8a3c", "GOOD": "#58b04c",
                    "DECENT": "#e65100", "POOR": "#c62828"}

    def mark(ans):
        if ans == "yes":
            return '<span class="yes">&#10003;</span>'
        if ans == "no":
            return '<span class="no">&#10007;</span>'
        return '<span class="na">—</span>'

    for model_dir in model_dirs:
        model = model_dir.name
        runs = json.loads(
            (model_dir / "replies.json").read_text())["runs"]
        evaluators = _load_evaluator_answers(model_dir)
        if not evaluators:
            print(f"== {model}: no evaluator answers yet — nothing "
                  "to report")
            continue
        for name, answers in evaluators.items():
            total = len(answers)
            yes = sum(1 for a in answers.values() if a == "yes")
            rate = yes / total if total else 0.0
            grade = _grade(rate)

            llm_data = None
            if name != "human":
                apath = model_dir / "assessment.json"
                if apath.exists():
                    llm_data = json.loads(apath.read_text())

            page = [f"<h1>Mechanics report — {H.escape(model)}</h1>",
                    f"<p class='sub'>evaluator: {H.escape(name)}</p>",
                    "<p class='sub'>Two arms per case: 'persona' "
                    "(the app's prompt as-is) and 'persona+line' "
                    "(prompt + the interrupt-handling line).</p>"]

            # overall per arm
            page.append("<h2>Overall score per arm</h2>")
            for arm in ARMS:
                v = [a for (arm_, _, _, _), a in answers.items()
                     if arm_ == arm]
                if not v:
                    continue
                y = sum(1 for a in v if a == "yes")
                r = y / len(v)
                g = _grade(r)
                color = grade_colors[g]
                page.append(
                    f"<div class='overall'>{_bar(r * 100, color)}"
                    f"<span class='score'>{arm}: {y}/{len(v)} "
                    f"({100 * r:.0f}%)</span>"
                    f"<span class='grade' "
                    f"style='color:{color}'>{g}</span></div>")

            # groups per arm
            page += ["<h2>Case groups per arm</h2>",
                     "<ul class='assessment'>"]
            for group in GROUPS:
                for arm in ARMS:
                    v = [a for (arm_, case, _, _), a in answers.items()
                         if arm_ == arm
                         and cases.get(case, {}).get("group") == group]
                    if not v:
                        continue
                    y = sum(1 for a in v if a == "yes")
                    r = y / len(v)
                    passed = r >= 0.75
                    # an llm assessment (assessment.json) overrides
                    # the static rule-based group line
                    line = ((llm_data or {}).get("assessment", {})
                            .get(group))
                    if not line:
                        line = ((GROUP_PASS_LINES if passed
                                 else GROUP_FAIL_LINES)
                                .get(group, ""))
                    color = "#58b04c" if passed else "#c62828"
                    verdict = "PASS" if passed else "FAIL"
                    page.append(
                        f"<li><b>{group}</b> / {arm} "
                        f"{_bar(r * 100, color)} {y}/{len(v)} "
                        f"<span class='chip {verdict.lower()}'>"
                        f"{verdict}</span>"
                        f"<span class='note'>{H.escape(line)}</span>"
                        f"</li>")
            page.append("</ul>")

            # judge notes (stage-2 review)
            reply_notes = (llm_data or {}).get("reply_notes") or {}
            if reply_notes:
                page += ["<h2>Judge notes</h2>",
                         "<p class='sub'>Borderline or unclear cases "
                         "and disagreements with the first stage, as "
                         "written by the judge.</p>"]
                for key in sorted(reply_notes):
                    page += ["<div class='run'>",
                             f"<p class='reply'>"
                             f"<b>{H.escape(key)}</b></p>"]
                    for probe, note in reply_notes[key].items():
                        page.append(
                            f"<p class='marks'><span class='um'>"
                            f"<b>{H.escape(probe)}</b> — "
                            f"{H.escape(str(note))}</span></p>")
                    page.append("</div>")

            # each case once: judge questions + both arms' runs
            for case in load_cases():
                case_runs = [r_ for r_ in runs
                             if r_["case"] == case["id"]]
                if not case_runs:
                    continue
                page.append(f"<h2>{H.escape(case['id'])} "
                            f"[{H.escape(case['group'])}]</h2>")
                for h in _render_history(case["history"]):
                    page.append(f"<p class='hist'>{H.escape(h)}</p>")
                page.append(f"<p class='msg'><b>You:</b> "
                            f"{H.escape(case['input'])}</p>")
                for probe in case["probes"]:
                    page.append(f"<p class='sub'>"
                                f"{H.escape(probe['id'])}: "
                                f"{H.escape(probe['judge'])}</p>")
                for arm in ARMS:
                    arm_runs = [r_ for r_ in case_runs
                                if r_["arm"] == arm]
                    if not arm_runs:
                        continue
                    page.append(f"<div class='runs'>"
                                f"<p class='sub'><b>{arm} arm</b></p>")
                    for r_ in arm_runs:
                        marks = []
                        for probe in case["probes"]:
                            ans = answers.get(
                                (arm, case["id"], r_["sample"],
                                 probe["id"]))
                            marks.append(
                                f"<span class='um'>{probe['id']} "
                                f"{mark(ans)}</span>")
                        marks = " ".join(marks)
                        page.append(
                            f"<div class='run'>"
                            f"<p class='reply'><b>Run {r_['sample']+1}"
                            f"</b> {marks}<br>"
                            f"{H.escape(r_['reply'])}</p></div>")
                    page.append("</div>")

            doc = ("<html><head><meta charset='utf-8'>"
                   "<style>" + REPORT_CSS + "</style></head><body>"
                   + "".join(page) + "</body></html>")
            # file name: suite + model + method (same convention as
            # the behavioral reports)
            if name == "human":
                method = "human"
            else:
                amain = model_dir / "answers.json"
                first = "jev" if name == "jev" else "llm"
                if amain.exists():
                    first = json.loads(
                        amain.read_text()).get("first_stage", first)
                method = first + ("-llm" if llm_data else "")
            out_dir = human_dir(HERE)
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / f"mechanics_{model}_{method}.html"
            out.write_text(doc)
            print(f"== {model} [{name}]: overall {yes}/{total} "
                  f"({100 * rate:.0f}%) {grade} -> {out}")
    return 0
