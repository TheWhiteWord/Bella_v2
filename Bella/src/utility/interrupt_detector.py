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
LIVE-TUNED (PH5 session 1, 2026-12-17): PH2's offline pick was 3, but
live natural interrupts are SHORT — "wait, stop" then silence — which
produces exactly 2 high windows. Consec-3 missed 3/3 live attempts;
consec-2 catches every firm stop in ~1.0-1.5 s from onset.

A confident-follower OR-path (confident window + borderline immediate
tail) existed briefly (sessions 5-8) to catch soft, gappy bursts; it
was REMOVED in session 8 after its first and only live effect: a
false stop on an amused reaction (story killed, garbled audio routed
as a turn). The live ledger showed zero stops ever depended on it —
every firm stop spans two consecutive windows and fires via streak —
while the streak path has held every live reaction class: laughs,
sympathy ("Oh, that's sad", p 0.89 single), amused words, sparse
reaction singles. The spec's asymmetry decides close calls: a false
interrupt kills an enjoyed story (killer failure); a missed soft
burst is recoverable — speak firmly and it fires in ~1 s.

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


class InterruptDetector:
    """Polls Jev over rolling monitor windows; triggers on a streak.

    One instance per playback turn. The loop starts `run()` as an
    asyncio task at turn start (THINKING, pre-first-audio included)
    and ends it via `is_active()` — normal turn end, shutdown, or the
    interrupt's own epoch bump.
    """

    def __init__(self):
        self._streak = 0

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
            if self._streak >= CONSECUTIVE_WINDOWS:
                tracer.event("interrupt.commit",
                             detector_model=DETECTOR_MODEL,
                             epoch=epoch)
                await self._maybe_await(on_interrupt())
                return

    @staticmethod
    async def _maybe_await(result):
        if asyncio.iscoroutine(result) or asyncio.isfuture(result):
            await result
