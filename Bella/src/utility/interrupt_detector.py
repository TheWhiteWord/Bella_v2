"""Jev-backed interrupt detector for the playback path (stage 1).

Policy module for barge-in (flag BELLA_BARGE_IN): while Bella thinks
or speaks the recorder stays live in monitor mode, and this detector
polls Jev on rolling windows with the turn-seeking question — the
discriminator PH2 measured as the only reliable separator of real
interruptions from listening reactions (presence-only questions
fire on 9/9 reaction takes; spike-c-evaluation.md).

The structure mirrors Fish Audio's ATD decode chain (aggregator ->
state machine -> bridge; research/fish-realtime1-survey.md §9.3):
the model scores each window, this module owns the streak grammar
and the trigger, the loop owns the action. A slow decision is a
skipped poll, never a backlog.

Parameters were MEASURED on the Spike C corpus (spike-c-evaluation.md):
window 1.0 s, hop 0.5 s, threshold p >= 0.6. The consecutive count is
LIVE-TUNED (PH5 sessions 1 and 5, 2026-12-17): PH2's offline pick was
3, but live natural interrupts are SHORT — "wait, stop" then silence —
which produces exactly 2 high windows before the streak dies. Consec-3
missed 3/3 live attempts; consec-2 catches sustained speech (~1.0-1.5 s
from onset) with no marginal reaction cost on the corpus.

The confident-follower OR-path is LIVE-MEASURED (session 5): users who
fail to stop her try SHORT bursts — one very confident window
(p >= CONFIRM_THRESHOLD) followed by a borderline tail window — then
wait, then retry; consec-2 misses every burst (0.90, 0.67, 0.64, 0.90,
each isolated). A confident window whose IMMEDIATE next decision clears
the much lower follower bar fires at the same latency the streak path
gives sustained speech. Measured against every recorded live laugh
sequence (session 4): laugh tails read 0.09-0.37, all below the
follower bar — laughs stay protected. Corpus marginal cost of the
OR-path: reaction_005 only ("amused", a 1.59 s burst — semi-interrupt
wording), already a recorded dense-scripted cost class; corpus
interrupt/silent costs unchanged. The reaction protection is the
QUESTION; the grammar only shapes what it lets through.

Transport failures are caught HERE — unlike the EOU decider, where
the recorder owns the fallback: a playback turn must never break
because the detector died. One failure degrades barge-in for the
rest of the turn via on_degraded (no retry storms).
"""
import asyncio

from ..inference import jev_client
from .tracer import tracer

# PH2-measured operating point (spike-c-evaluation.md).
INTERRUPT_QUESTION = "Is the speaker trying to interrupt and take the turn?"
TRIGGER_THRESHOLD = 0.6
CONSECUTIVE_WINDOWS = 2  # live-tuned (see module docstring); PH2 offline pick was 3
WINDOW_SECONDS = 1.0
HOP_SECONDS = 0.5
DETECTOR_MODEL = "jev"
# Live-measured session 5: short interrupt bursts vs laugh tails.
CONFIRM_THRESHOLD = 0.8
FOLLOWER_THRESHOLD = 0.4


class InterruptDetector:
    """Polls Jev over rolling monitor windows; triggers on a streak.

    One instance per playback turn. The loop starts `run()` as an
    asyncio task at turn start (THINKING, pre-first-audio included)
    and ends it via `is_active()` — normal turn end, shutdown, or the
    interrupt's own epoch bump.
    """

    def __init__(self):
        self._streak = 0
        self._prev_confident = False

    async def run(self, window_source, on_interrupt, is_active,
                 on_degraded=None, epoch=None):
        """Poll until trigger, degradation, or turn end.

        Args:
            window_source: callable -> int16 ndarray; the recorder's
                current WINDOW_SECONDS snapshot (monitor mode).
            on_interrupt: the loop's interrupt action (may be async);
                called exactly once, on the trigger.
            is_active: callable -> bool; False ends the task.
            on_degraded: optional (may be async); called once when
                the first Jev decision fails — the loop re-pauses the
                recorder for the rest of the turn.
            epoch: the loop's turn epoch, carried into the commit
                trace for correlation with turn.commit.
        """
        while is_active():
            await asyncio.sleep(HOP_SECONDS)
            if not is_active():
                return
            window = window_source()
            try:
                decision = await jev_client.decide(window, INTERRUPT_QUESTION)
            except Exception as e:
                tracer.event("interrupt.degrade",
                             detector_model=DETECTOR_MODEL,
                             error=repr(e)[:120])
                if on_degraded is not None:
                    await self._maybe_await(on_degraded())
                return
            p = decision.p_true
            if p >= TRIGGER_THRESHOLD:
                self._streak += 1
            else:
                self._streak = 0
            tracer.event("interrupt.detect",
                         p_true=round(p, 4),
                         window_s=WINDOW_SECONDS,
                         streak=self._streak)
            # Two live-measured fire paths, same latency class:
            # sustained speech -> consecutive streak; short confident
            # burst -> confident window + borderline immediate tail.
            fired = (self._streak >= CONSECUTIVE_WINDOWS
                     or (self._prev_confident
                         and p >= FOLLOWER_THRESHOLD))
            self._prev_confident = p >= CONFIRM_THRESHOLD
            if fired:
                tracer.event("interrupt.commit",
                             detector_model=DETECTOR_MODEL,
                             epoch=epoch,
                             trigger=("streak" if self._streak >= CONSECUTIVE_WINDOWS
                                      else "confident-follower"))
                await self._maybe_await(on_interrupt())
                return

    @staticmethod
    async def _maybe_await(result):
        if asyncio.iscoroutine(result) or asyncio.isfuture(result):
            await result
