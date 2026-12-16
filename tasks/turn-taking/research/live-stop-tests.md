# Live stop tests — scripted

You are not the classifier — the script is. Say the exact lines, one
test per app run, and the trace does the rest. Run the app IN YOUR OWN
TERMINAL so you can see her state live ("Waiting for voice...",
"Thinking...", "Assistant:") and time your moves.

## How to run a test (every test, same 4 steps)

1. In YOUR terminal, from the repo root:

   ```bash
   env -u LD_LIBRARY_PATH BELLA_EOU=1 BELLA_BARGE_IN=1 \
     uv run python Bella/main.py
   ```

   Wait for "Voice Assistant ready!" and "Waiting for voice...".

2. Do ONLY the current test. Say the lines exactly as written.
3. Say "exit" to close the app.
4. Tell the agent "test <number> done" — the agent reads the trace,
   records the result, and tells you the next test.

## The tests (in order)

### TEST 1 — stop her while she is THINKING

- Say: **"Bella, tell me a story about a pirate."**
- The INSTANT you finish that sentence — while the terminal still
  shows "Thinking..." and before you hear her voice — say:
  **"Wait, hold on a second."**
- Then stay quiet.
- Expected: she stops before really starting; "Wait, hold on a
  second." becomes your next turn (you'll see it as "You said:").
- Terminal cue: your line must land while "Thinking..." is on screen.

### TEST 2 — stop her during her LAST sentence

- Say: **"Bella, tell me a short story."**
  (A joke is too short — there is no last-sentence window to catch.)
- Let her speak. When she is clearly near the end (her last sentence),
  say: **"Hold on, stop for a second."**
- Then stay quiet.
- Expected: her playback stops within about a second of your speech;
  no leftover audio; your line becomes the next turn ("You said:").

### TEST 3 — reactions must NOT stop her, then a real stop must

- Say: **"Bella, tell me a story about a cat."**
- While she speaks, react TWICE without wanting to stop her — one
  sympathy-style **"oh no"** and one short laugh — a few seconds
  apart.
- Expected: she keeps telling the story through both reactions.
- When the story is close to its end, stop her for real:
  **"Okay stop, that's enough."**
- Expected: she stops within about a second; the story does not
  continue.

## Results log

| Test | Date | Result | Verdict | Fix | Status |
|------|------|--------|---------|-----|--------|
| A (sup sustained) | 2026-12-17 | streak fire ~1.5 s, promote clean | PASS | — | done |
| A-var | 2026-12-17 | 2 streak stops; chat model resumed old story (response layer, recorded cost) | stop PASS / response recorded | none (user decision) | done |
| B (short firm) | 2026-12-17 | "hey, stop." streak fire ~1.0 s; response read it as criticism (recorded cost) | PASS (mechanism) | none | done |
| C (bursts+reactions) | 2026-12-17 | sympathy held; amused reaction FALSE-FIRED via follower path -> path REMOVED | follower path removed | see NOTES s8 | done |
| D-improvised | 2026-12-17 | repeat-after-me game hit both design seams (staging pause committed p 0.975; mid-playback neutral sentence discarded) | not a test — game behavior | none | done |
| 1 | 2026-12-17 | Thinking-phase stop FIRED pre-first-audio (p 0.86/0.97, ~1.5 s from onset, streak); her turn cut with zero audio played; line routed ("Hold on."). FELT miss: chat model answered the bare "Hold on." by starting the pirate story — the recorded response-layer cost, third appearance. Verdicts from here on are TRACE-based | PASS (mechanism) | response layer recorded | done |
| 2 | 2026-12-17 | Take 1: joke was ~3 s — line landed after playback ended, became a normal turn (no stop possible; not a mechanism issue). Take 2: stop FIRED mid-punchline (p 0.81/0.60) — but promote's VAD guard missed the soft stop line and DROPPED the utterance (no promote trace; "Gone." later started a fresh turn). DEFECT FOUND AND FIXED: promote now salvages the last 2.5 s when VAD boundaries are missing (boundaries=fallback trace), STT judges the audio | PASS (fire) / FIXED (dropped-utterance bug) | VAD-miss fallback in promote | done — CONFIRMED (rerun: fire mid-story, promote boundaries=vad, full line routed: "Hold on, stop one second. I've got a call.") |
| 3 | | | | | pending |

## History (superseded protocol)

The earlier A-E case definitions and per-case run log are in git
history (this file, commits before 2026-12-17 evening); the findings
live in phases/NOTES.md sessions 1-8 and the live-traces/ archive.
