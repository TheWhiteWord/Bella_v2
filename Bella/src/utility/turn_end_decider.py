"""Jev-backed end-of-utterance decider for the listening path.

Policy module for stage-2 turn-taking (flag BELLA_EOU): when the
recorder's VAD silence tracking raises a turn-end candidate, this
decider answers "has the speaker actually finished?" with one Jev
query over the buffer tail — prosody and content, not just silence
length. The recorder owns the candidate pacing and the fallback; this
module owns the question, the threshold, and the force ceiling.

Parameters are MEASURED on the Spike C corpus
(tasks/turn-taking/research/spike-c-evaluation.md): the threshold
sweep was flat 0.3-0.7 (0.5 picked as the midpoint), and the force
ceiling exists so a decision model can never hang a turn — 5 s of
total silence commits without a query.

Transport failures are NOT caught here: jev_client.decide raises and
the recorder's fallback policy (fixed BELLA_TURN_SILENCE timer) takes
over. A cold Jev (2.4 s load vs the 0.5 s decide timeout) surfaces
the same way — warm_models warms it at startup.
"""
from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..inference import jev_client
from .tracer import tracer

# PH2-measured operating point (spike-c-evaluation.md).
EOU_QUESTION = "Has the speaker finished their current conversational turn?"
COMMIT_THRESHOLD = 0.5
FORCE_COMMIT_SILENCE_S = 5.0


@dataclass
class CommitDecision:
    """One decider verdict.

    source is "eou" when a Jev query decided, "eou-force" when the
    silence ceiling forced the commit without a query. On a hold
    (commit=False) the source is the query's "eou" and p_true/wall_ms
    carry the query that said hold.
    """
    commit: bool
    source: str
    p_true: Optional[float] = None
    wall_ms: Optional[float] = None


class JevTurnEndDecider:
    """Answers turn-end candidates; attached to the recorder when
    config.eou() is ON (the recorder stays generic and never imports
    this module itself)."""

    async def should_commit(
        self, tail: np.ndarray, silence_s: float
    ) -> CommitDecision:
        """Decide one candidate.

        Args:
            tail: int16 mono 16 kHz audio ending at the candidate
                (the recorder snapshots ~the last 8 s).
            silence_s: seconds of continuous silence at the candidate.

        Returns:
            CommitDecision; commit=True means the turn should stop.

        Raises:
            Whatever jev_client.decide raises (JevClientError,
            httpx errors) — the caller implements the fallback.
        """
        if silence_s >= FORCE_COMMIT_SILENCE_S:
            tracer.event("eou.force", source="eou-force",
                         silence_s=round(silence_s, 2))
            return CommitDecision(commit=True, source="eou-force")

        decision = await jev_client.decide(tail, EOU_QUESTION)
        tracer.event("eou.query",
                     p_true=round(decision.p_true, 4),
                     wall_ms=round(decision.wall_ms, 1),
                     threshold=COMMIT_THRESHOLD)
        return CommitDecision(
            commit=decision.p_true >= COMMIT_THRESHOLD,
            source="eou",
            p_true=decision.p_true,
            wall_ms=decision.wall_ms,
        )
