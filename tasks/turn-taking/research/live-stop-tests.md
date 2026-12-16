# Live stop tests — barge-in, one case at a time

Focused protocol (agreed 2026-12-17): we were fixing several cases at
once and losing track. Stops are tested as INDEPENDENT cases, one app
run per case, one case at a time. Everything else (reactions, story
attribution, EOU tuning) is parked until the stop cases are settled.

## The cases

| # | Case | How to do it | Expected today |
|---|------|-------------|----------------|
| A | Sustained phrase | Ask for a story; while she speaks, stop her with a full phrase, ~1.5 s+ of speech ("hold on a second, stop for a moment"). 2-3 takes. | Fires ~1.0-1.5 s from speech onset (streak or confident-follower path). |
| B | Short burst | Same setup, stop her with ~0.5-0.8 s ("hey, stop"). 2-3 takes. | Known floor: does NOT fire (measured indistinguishable from a word-reaction at 1.0 s windows; see NOTES session 7). Run it to get the real audio's scores on record. |
| C | Repeated short bursts | Same setup, stop her with 3-4 short bursts, 2-3 s apart, without speaking long. | Mostly misses today; the decision after B's data is whether to add a persistent-attempt rule (reaction cost attached). |
| D | Interrupt while THINKING | Ask a question, then immediately interrupt BEFORE she starts speaking. | Fires (detector polls from turn start; tested session 3). |
| E | Interrupt during the last sentence | Let the story run, stop her during the final sentence / playback tail. | Fires (tail raced in both stream cells). |

## Run protocol (per case, per run)

1. Fresh app launch (trace resets at start — one run = one case):
   `BELLA_EOU=1 BELLA_BARGE_IN=1 uv run python Bella/main.py`
   log at `/tmp/bella-<case>.log`.
2. Do ONLY the case's takes. Say "exit" (or tell the agent) when done —
   the app closes, the run is complete.
3. The agent archives the run: trace copied to
   `live-traces/<case>-<n>.jsonl`, result recorded in the table below,
   fix (if any) made and committed BEFORE the next case starts.

## Run log

| Run | Case | Date | Result | Latency | Verdict | Fix | Status |
|-----|------|------|--------|---------|---------|-----|--------|
| 1 | A | 2026-12-17 | 1 take: streak fire (p 0.875/0.943), promote took full utterance, next turn normal | ~1.5 s from onset | PASS | none | done |
| 2 | A-variant | 2026-12-17 | 2 takes: stop fired both times (streak, ~1.2-1.5 s), promote + STT full both times. BUT chat model RESUMED the interrupted story, ignoring the interrupt content ("Hold on one second. I'm getting a call." -> she continued the Whiskers story); second interrupt she acknowledged oddly ("What's got you so preoccupied?") | stop ~1.2-1.5 s | MIXED: stop infra PASS, interrupt-content response FAIL (chat model, third member of the cut-off-entry family — see NOTES session 6) | user decision: record as chat-model cost, revisit at acceptance | done |
| 3 | B | 2026-12-17 | 1 take: firm "hey, stop." fired via streak (p 0.99/0.97), ~1.0 s from onset, promote + STT clean. BETTER than the measured floor (session-7 miss was a shorter/softer burst). Her reply read the stop as story criticism ("What's wrong with that? How so?") — the recorded chat-model response cost, same family as run 2 | ~1.0 s | PASS (mechanism); response = recorded cost | none | done |
| 4 | C (+reactions mixed in) | 2026-12-17 | 1 clean stop fire (streak 0.84/0.91, promoted "Thank you."); 3 isolated highs during playback (p 0.67/0.77/0.93) did NOT fire — reaction or attempt, unresolvable from the trace (discarded clips were untraced). FIX: cleanup now STTs discarded monitor clips into interrupt.discard trace events — future runs classify themselves | fire ~1.0 s | INCONCLUSIVE this run; instrumentation added | interrupt.discard tracing (this commit) | done — rerun if needed |
| 5 | C rerun (+reactions) | 2026-12-17 | interrupt.discard instrumentation worked: sympathy "Oh, that's sad." held (single p 0.89, story continued, discard traced); both stop attempts fired via streak (~1 s); BUT amused reaction FALSE-FIRED via confident-follower (p 0.92 + tail) — story killed, garbled audio routed | stops ~1 s | FAIL on reactions via follower path — LED TO ITS REMOVAL | confident-follower path REMOVED (user decision): zero live stops ever depended on it; streak-only reinstated | done |
| 6 | D | | | | | | pending |
| 6 | E | | | | | | pending |

## Prior evidence (sessions 1-7, NOT focused runs — context only)

- Sustained interrupts fired in sessions 3, 4, 5, 6 at ~1.0-1.5 s.
- THINKING-phase interrupt worked (session 3).
- Short bursts missed (sessions 5, 7); the follower path (session-5
  fix) catches bursts with a spoken tail, not silent-tail bursts.
- Repeated short bursts mostly missed (session 7); reactions during
  the same session's story were correctly NOT fired (protection held).
- Measured floors and question-variant sweeps: NOTES PH5 sessions 5-7.

## Decision pending after B + C data

The one real trade: catching shorter stops means letting some emphatic
word-reactions through. The spec made the false-interrupt the killer
failure (a killed story the user was enjoying); a missed short stop is
recoverable (speak longer). After B and C have real data, the user
decides with the numbers in front: accept the floor, or trade.
