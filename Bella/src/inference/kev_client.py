"""Client for Kev text decision requests (TypeSafe System One API).

Kev-4B is a decision model: it reads one text STATE and answers typed
questions about it with calibrated probabilities, in a single
prefill-only pass (no text generation). A `noul` question returns
P(true). It is served by llama.cpp's native TypeSafe-compatible
route behind llama-swap at /upstream/kev_4b/v1/systemone, and this
module is its only speaker, so every consumer shares one transport
pinned by tests.

The questions of one request are answered independently over the
shared state, so callers batch a reply's whole probe set into ONE
request (the state is computed once, each question is its own row).
Text states only — audio decisions (EOU, barge-in) belong to
jev_client on the audio model.

Transport only: build, POST, parse, raise. No policy — thresholds,
state composition and question texts belong to the callers.
"""
import httpx

from . import config

# The model id registered on the llama-swap plane; carried on the wire
# for router compatibility (the direct upstream route ignores it).
KEV_MODEL = "kev_4b"


class KevClientError(RuntimeError):
    """A decision request could not be made or its response is bad."""


async def decide_text(state: str, questions: dict, timeout: float = 30.0) -> dict:
    """Ask Kev any number of noul questions about one text state.

    Args:
        state: The text to judge (kept verbatim; the caller composes
            it — context, input, reply — in the shape it wants judged).
        questions: {question_id: question text}. Ids are arbitrary and
            only need to be unique within the request; the answers come
            back under the same keys.
        timeout: HTTP timeout for the whole request.

    Returns:
        {question_id: p_true} — the calibrated P(true) per question.

    Raises:
        KevClientError: empty state, empty/blank question, a missing or
            malformed answer, or a probability out of range — never a
            silent default. httpx errors propagate for transport
            failures (unreachable endpoint, non-200, timeout) —
            callers own the fallback policy.
    """
    if not isinstance(state, str) or not state.strip():
        raise KevClientError("state must be a non-empty string")
    if not isinstance(questions, dict) or not questions:
        raise KevClientError("questions must be a non-empty {id: text} mapping")
    for qid, question in questions.items():
        if not isinstance(question, str) or not question.strip():
            raise KevClientError(f"question {qid!r} must be a non-empty string")

    payload = {
        "model": KEV_MODEL,
        "state": state,
        "questions": {qid: {"type": "noul", "instructions": question}
                      for qid, question in questions.items()},
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(config.kev_systemone_url(), json=payload)
        response.raise_for_status()
        body = response.json()

    answers = _parse_answers(body, questions)
    return {qid: answers[qid] for qid in questions}


def _parse_answers(body: dict, questions: dict) -> dict:
    """Extract {question_id: p_true} from a /v1/systemone response.

    Strict parse: every asked question must have a noul answer with a
    probability in [0, 1]. A missing answer, a wrong type, or a
    non-numeric probability is a KevClientError, never a silent
    default.
    """
    if not isinstance(body, dict) or not isinstance(body.get("answers"), dict):
        raise KevClientError("response has no answers object")
    parsed = {}
    for qid in questions:
        try:
            answer = body["answers"][qid]
            if answer.get("type") != "noul":
                raise KevClientError(
                    f"answer {qid!r} has type {answer.get('type')!r}; "
                    "expected 'noul'")
            p_true = float(answer["noul"])
        except KeyError as e:
            raise KevClientError(
                f"answer {qid!r} is missing field {e}") from e
        except (TypeError, ValueError) as e:
            raise KevClientError(
                f"answer {qid!r} has a malformed field: {e}") from e
        if not 0.0 <= p_true <= 1.0:
            raise KevClientError(f"probability out of range for {qid!r}: {p_true}")
        parsed[qid] = p_true
    return parsed
