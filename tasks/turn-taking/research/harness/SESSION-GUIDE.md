# Spike C recording session — guide

This is your script for recording the evaluation corpus. It takes
about 25 minutes. The corpus measures whether Jev endpointing and
barge-in detection work on YOUR real voice and YOUR real room — so
the only rule that matters is: **behave the way you really behave
with Bella, don't perform**.

## Before you start

1. The inference plane is up and quiet (no other GPU jobs — a big
   model claiming the GPU evicts Bella's models and stalls takes).
2. From the repo root:

   ```bash
   env -u LD_LIBRARY_PATH uv run python \
     tasks/turn-taking/research/harness/record_corpus.py --check
   ```

   Everything must say ok; generate the playback story when offered
   (or pass `--generate-story`).
3. Headset on, its mic selected as the default PulseAudio source,
   room quiet, music off. You will hear Bella's story in the headset
   for the playback classes — if you need a specific sink, pass
   `--sink <name>`.

Then run the tool without arguments and pick classes from the menu.
An optional note per take is fine (e.g. "pause felt long"); a bad take
can be discarded by deleting its WAV and its row from
`corpus/MANIFEST.md` + `corpus/labels.json`.

## The classes, in this order

**1. `turn` — 10 takes.** One complete conversational turn per take:
a question, a request, an answer, a remark — varied, like real turns
in a conversation with Bella. Natural length (one breath, not a
monologue). Press Enter, start speaking right away, and press Enter
again as soon as you finish — long dead air between the start and the
speech pollutes the take (there is no playback in this class: Bella is
silent while you speak, exactly like the real loop; "talking to her"
is only in your head, for natural prosody). When you finish, stay
quiet: a 3 s silence tail is kept, and that tail is what the
endpointing is measured against.

**2. `pause` — 8 takes.** The headline test. Start a sentence, pause
2-4 seconds in the middle as if you are genuinely thinking about what
to say next (do NOT end the sentence — an unfinished clause, then the
pause, then the completion). No playback here either — speak into
silence. Today's fixed timer cuts you off here; this corpus is what
shows whether Jev does better. Make the pauses feel like real
hesitation, not a counted wait. The clean shape is one clause, ONE
pause, one completion.

**3. `playback-silent` — 5 takes.** Bella's story plays in your
headset; you listen and stay silent. Do not mutter, do not hum. This
is the control: the barge-in detector must stay silent on it.

**4. `playback-interrupt` — 6 takes.** The story plays; part-way
through, interrupt her the way you actually would when she got
something wrong or you want to change the subject — "wait, stop, go
back a second", "no no, listen—". A full short utterance, then stay
quiet for the tail. Vary the timing (early, mid, late in the story).

**5. `reaction` — 8 takes.** The story plays; react to it WITHOUT
wanting to stop her — "aah funny", a laugh, "mm-hm", "oh no", an aside
to yourself. Two or three reactions per take, spread through the
story, then let it finish. This is the class that decides whether
your natural reactions get mistaken for interruptions.

## After the session

Tell the agent the session is done. The evaluation runner replays the
corpus through Jev and produces the report that decides: the EOU
parameters, the interrupt trigger, and whether stage 1 runs on Jev
windows or falls back to Silero.
