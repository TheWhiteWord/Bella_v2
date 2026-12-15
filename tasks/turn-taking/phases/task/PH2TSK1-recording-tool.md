# PH2TSK1 — Guided recording tool + session guide

Project: Bella, a realtime voice assistant against a local inference
plane. Feature: turn-taking; this task builds the Spike C recording
tool the user will run to produce the evaluation corpus. Plan:
`tasks/turn-taking/plan.md` (PH2); phase file:
`tasks/turn-taking/phases/PH2-spike-c-evaluation.md`.

One task at a time. Before starting, read `phases/NOTES.md` — entries
against this task plus every phase-level entry (esp. the PH1 finding:
real mic captures only, never synthetic audio). After finishing,
append a final brief here and file discoveries to NOTES.md.

## What to build

`tasks/turn-taking/research/harness/record_corpus.py` — an interactive
CLI that guides the user through recording the corpus classes and
writes labeled WAVs, plus `harness/SESSION-GUIDE.md` the user reads
before the session.

Files:

- `tasks/turn-taking/research/harness/record_corpus.py` — the tool.
- `tasks/turn-taking/research/harness/SESSION-GUIDE.md` — the user's
  script for the session.
- `tasks/turn-taking/research/harness/story.txt` — the playback story
  text (committed; regenerable Bella-voice audio).
- `tasks/turn-taking/research/corpus/` — output: WAVs (gitignored),
  `MANIFEST.md` + `labels.json` (committed).
- `.gitignore` additions for the corpus audio.

## Directives

1. **Capture path mirrors the app**: `parec --format=s16le --rate
   16000 --channels 1` (the recorder's exact source settings), WAV
   output 16 kHz mono int16. Read the pipe from a thread so the
   capture never blocks on a full pipe.
2. **Classes** (the spec's corpus):
   - `turn` — one complete conversational turn. Enter starts, Enter
     stops, then a 3 s REAL post-roll keeps recording (the silence
     tail must be captured room silence, not appended zeros — PH1's
     finding: digital silence is not captured silence).
   - `pause` — an utterance with a deliberate 2-4 s mid-sentence
     thinking pause; same flow.
   - `playback-silent` — Bella's story plays on the headset while
     the mic records; the user stays silent. `paplay` for playback
     (`--sink` passthrough; default sink otherwise), mic records
     concurrently.
   - `playback-interrupt` — story plays; mid-way the user starts
     speaking a real interrupt ("wait, stop, go back...").
   - `reaction` — story plays; the user reacts naturally ("aah
     funny", laughs, "mm") WITHOUT interrupt intent.
   For playback classes: playback and mic stop together on Enter
   (plus post-roll); playback longer than the class needs is fine —
   the runner slices windows.
3. **Playback audio**: `corpus/playback_story.wav`, generated once
   from `harness/story.txt` (~90-120 s of Bella-voice storytelling)
   via the plane's TTS — POST `{BELLA_TTS_BASE_URL|BELLA_BASE_URL}/
   audio/speech` with `{model: BELLA_TTS_MODEL, input: <story>,
   voice: BELLA_TTS_VOICE, response_format: "wav"}` (the app's
   non-streaming payload). `--playback-file <wav>` skips generation;
   `--check` reports whether the file exists. Load `Bella/.env`
   (dotenv, no override).
4. **Labels**: every recording appends to `corpus/labels.json`
   (machine-readable: file, class, note, timestamp) and a row to
   `corpus/MANIFEST.md` (human-readable: file, class, note). The
   interactive prompt offers an optional one-line note per take
   (e.g. "pause was ~3 s"); empty note is fine.
5. **Re-takes**: each save increments a per-class counter; the user
   can delete a bad take's WAV by filename and remove its rows —
   document that in the guide (the runner trusts labels.json).
6. **Non-interactive modes** for smoke and scripted use:
   `--class <c> --seconds N --count K` records K fixed-duration
   captures (no prompts, no playback needed); `--out-dir` overrides
   the corpus dir (smoke runs must not pollute the corpus);
   `--check` validates: plane reachable (GET models), corpus dir
   writable, playback file present/absent, parec available.
7. **No app imports** — the tool is standalone (stdlib + dotenv +
   httpx); it must run before/without the app and never touch
   `src/`.
8. Smoke evidence in the final brief: `--check` output, one
   `--seconds 2 --out-dir /tmp` capture that opens as a valid 16 kHz
   mono WAV, and the playback story generated (or its generation
   verified) with the observed duration.

## Checklist

- [x] Capture path mirrors the app (parec 16k mono s16le, threaded
      drain, WAV output).
- [x] All five classes with per-class instructions; post-roll on
      interactive takes; playback classes run paplay + mic together.
- [x] Playback story generated from `harness/story.txt` via the plane
      TTS (non-streaming payload); `--playback-file` alternative.
- [x] labels.json + MANIFEST.md appends; per-class counters; notes.
- [x] Scripted mode + `--check` + `--out-dir`; corpus audio
      gitignored, manifest/labels committable.
- [x] SESSION-GUIDE.md with per-class instructions and counts.
- [x] Smoke: check green, 2 s capture valid, story generated.
- [x] Full app suite green; final brief appended; NOTES filed.

## Final brief (2026-12-16)

**Done**: `harness/record_corpus.py` (interactive recorder, 5 classes,
Enter-driven takes with a 3 s REAL post-roll tail, paplay+parec for
playback classes, per-class counters from labels, optional notes,
`--check` / `--class --seconds --count` / `--out-dir` / `--sink` /
`--playback-file` / `--generate-story`), `harness/SESSION-GUIDE.md`
(user script: session order, counts 10/8/5/6/8, naturalness rules),
`harness/story.txt` (361-word story), `.gitignore` entries for corpus
audio + raw results. Standalone — no app imports; only stdlib +
dotenv + httpx.

**Smoke evidence** (2026-12-16): `--check` all ok (parec, paplay,
plane, corpus dir, story 100 s); scripted 2 s capture → valid WAV,
16 kHz mono int16, 1.92 s; playback story generated via the plane
(`qwen3_tts`/`clara`, non-streaming) → `corpus/playback_story.wav`,
100 s. App suite 223 passed, 3 live deselected.

**Fixes during smoke**: `httpx.Timeout` needs a default with partial
params (`Timeout(300.0, connect=10.0)`); `--generate-story` made
one-shot (it previously fell through to the interactive menu and
crashed on closed stdin in scripted contexts).

**Files touched**: new `tasks/turn-taking/research/harness/
record_corpus.py`, `SESSION-GUIDE.md`, `story.txt`;
`.gitignore` additions. No app code.
