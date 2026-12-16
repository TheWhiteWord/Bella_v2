# Fish Audio Realtime1-Mini-ATD — survey for a turn-taking cascade

**Status:** research survey, read-only. I did not load the weights or run inference; everything below is from the model card, the technical report, the released code/config/tokenizer, and the linked docs. Line numbers for released code refer to the initial-release snapshot commit `86d58f08907d3c9f304eff936109f586516fb2d2` on `main`.

**Source tags used inline:** `[MC]` model card · `[P]` technical report (arXiv:2612.21921) · `[CFG]` `config.json` · `[CODE]` released Python in the model repo · `[SRV]` `fishaudio/fish-realtime/realtime/atd_server/README.md` · `[EVAL]` `fishaudio/fish-realtime/evals/duplex_interaction/README.md` · `[LIC]` `LICENSE` in the model repo · `[HF]` Hugging Face model page/tree/API.

**Scope:** questions 1–5 from the survey brief. Out of scope: evaluating Fish TTS/LLM products beyond what the card needs for context, and recommending adoption of this model. The last section is about what transfers to a cascade with a tiny decision model; it is not a proposal to swap the stack.

---

## 1. What the model is, and what it is not

`fishaudio/realtime1-mini-atd` is the open-weight multilingual streaming **Automatic Turn Detection (ATD)** model behind Fish Audio Realtime1-Mini, a full-duplex real-time voice agent. It reads only the user's raw 16 kHz microphone stream plus a binary per-chunk assistant-state token, and emits one turn token every **320 ms** chunk in a single non-autoregressive forward pass. It is designed to drop into modular voice-agent pipelines without an external VAD or ASR dependency [MC][P abstract].

It is not:

- an ASR or transcript model — it emits turn classes, not words;
- a speaker-diarization model — it assumes the input channel is the user's channel;
- a full-duplex end-to-end speech model — it is a modular turn classifier paired with a Thinker and a TTS;
- a semantic verifier — it judges semantic completeness from audio, but the Fish cascade adds a separate zero-temperature semantic pause-verification pass on the Thinker before committing playback in some cases [P §5.1, App. B];
- a model with a published non-verbal/reaction taxonomy — laughter is given as an example of `backchannel`, not as a separate class [MC][P Table 9].

Its advertised role is to replace VAD endpointing with a learned per-chunk decision that supports: revocable speculative reply drafting, mid-turn pause waiting, backchannel-vs-barge-in separation, and background/third-party filtering across languages [MC].

The model is one component of the Realtime1-Mini suite: ATD + Realtime1-Mini-Thinker + a streaming TTS (Drama 3 or S2-Pro in the card's examples). The paper's cascade numbers use Thinker + Drama 3 on three H200s; the open-weight evaluation package uses Thinker + S2-Pro; the hosted API uses a different 160 ms turn detector and its own TTS. Those are different systems and are not directly comparable [EVAL][P App. B].

---

## 2. The turn-taking formulation and the actual token vocabulary

### 2.1 The decision is per 320 ms window, not per generated token

ATD classifies each 320 ms chunk into one of **eight turn tokens**: three background tokens (`user silent`, `user speaking`, `third party`) and five event tokens (`turn taken`, `backchannel`, `eager end of turn`, `resumed`, `end of turn`) [MC][P §2.3]. The eight are a **vocabulary**, not eight sequential outputs. The model emits one distribution per chunk and does not sample autoregressively.

The paper's chunk row is:

```text
[t_k, <|audio_start|>, a_{k,0}, a_{k,1}, a_{k,2}, a_{k,3}, <|audio_end|>, s_k]
```

where `t_k` is the turn slot, `a_{k,0..3}` are the four causal-audio-encoder embeddings for the 320 ms chunk, and `s_k` is the input-only assistant-state token (`<|asst_playing|>` or `<|asst_idle|>`) [P §2.3, Eq. 1].

On the first chunk (`k=0`), `t_0` holds the initial background token, typically user silent. On every subsequent chunk (`k>=1`), `t_k` is the fixed placeholder `<|turn_slot|>`, so the model never reads back its own previous predictions and runs a single non-autoregressive forward pass per chunk [P §2.3; MC].

At each chunk, the model predicts from the backbone hidden state `h_k` at the assistant-state position `s_k`. Output scoring is restricted to the eight turn tokens `T`:

```text
y_k = argmax_{v in T} E_v^T h_k
p_k(v) = exp(E_v^T h_k) / sum_{u in T} exp(E_u^T h_k)
```

where `E_v` is row `v` of the output embedding matrix `E` [P §2.3, Eq. 2]. The released code computes the full LM head at the last position (252,288-way) and then slices the eight turn IDs and re-normalizes; this is the constrained 8-way readout, not a separate classification head [CODE `streaming_engine.py:333-347`; `modeling_fish_atd.py:438-476`]. The LM head is tied to the input embedding matrix [CFG `tie_word_embeddings: true`; `modeling_fish_atd.py:373-382`].

The model's `generate()` is deliberately overridden to raise `NotImplementedError`; use incremental 8-token chunk prefills (`new_cache()`, `embed(...)`, `model(..., past_key_values=cache, use_cache=True, logits_to_keep=1)`) via `streaming_engine.py` or `quickstart.py` [CODE `modeling_fish_atd.py:478-484`; MC Quickstart].

### 2.2 The documented vocabulary, verbatim

The model card's table is the primary documentation. It lists 11 rows: 8 turn tokens (3 background + 5 events) and 3 input/state tokens. The paper's Appendix A, Table 9 lists the same 11 "turn and state tokens" plus says they are added alongside the audio-start and audio-end control tokens [P App. A, Table 9].

Pipes in token names are escaped as `\|` in this markdown table; the actual token is `<|...|>`.

| Category | Token (verbatim) | ID | Meaning (model card) | Recommended voice-agent action (model card) |
|---|---|---|---:|---|
| Background | `<\|background_user_silent\|>` | 252230 | User is silent | No action (advances silence counters) |
| Background | `<\|background_user_speak\|>` | 252221 | User is speaking | No action (resets silence counters) |
| Background | `<\|background_third_party\|>` | 252231 | Non-user speech or interfering sound while user is silent | Treat as non-user audio (advances silence counters) |
| Event | `<\|user_turn_taken\|>` | 252232 | User starts a turn or barges in with semantic content (or any utterance while idle) | Stop playback, cancel any draft reply, and open user speech segment |
| Event | `<\|user_backchannel\|>` | 252227 | Brief contentless user utterance (acknowledgment, filler, laugh) while assistant is playing | While assistant playing: ignore; while idle: handle as turn taken |
| Event | `<\|user_turn_end_eager\|>` | 252233 | Eager end of turn — user paused after a semantically complete utterance | Close user segment and begin drafting reply speculatively; hold playback |
| Event | `<\|user_turn_resumed\|>` | 252234 | User resumes speaking after an eager end of turn before commit | Discard draft, reopen user segment, and roll back reply model state |
| Event | `<\|user_turn_end\|>` | 252229 | End of turn — committed after confirmation window or silence timeout | Commit turn and play ready draft if available, or generate and play |
| Assistant state | `<\|asst_playing\|>` | 252235 | Assistant reply is in progress (from first played audio to final audio) | Supplied by caller per chunk |
| Assistant state | `<\|asst_idle\|>` | 252236 | No assistant reply in progress | Supplied by caller per chunk |
| Turn slot | `<\|turn_slot\|>` | 252237 | Fixed placeholder in the turn slot (`ctx_chunk >= 1`) | Supplied by engine (`feedback="none"`, no output feedback) |

Source: [MC Turn & State Vocabulary table]; IDs and order also in [CFG `turn_detection.turn_token_ids` / `background_token_ids` / `state_token_ids` / `turn_slot_token_id`].

Verbatim token strings, one per line (IDs in parentheses):

```text
<|background_user_silent|>   (252230)
<|background_user_speak|>    (252221)
<|background_third_party|>   (252231)
<|user_turn_taken|>          (252232)
<|user_backchannel|>         (252227)
<|user_turn_end_eager|>      (252233)
<|user_turn_resumed|>        (252234)
<|user_turn_end|>            (252229)
<|asst_playing|>             (252235)
<|asst_idle|>                (252236)
<|turn_slot|>                (252237)
```

The paper's Table 9 wording is slightly different in places; the key variants are:

- `<|user_turn_taken|>` — "User starts a turn with speech carrying semantic content under any assistant state, or with a contentless utterance while the assistant is _idle_." Action: "Stop playback, cancel any draft reply, and open the user segment."
- `<|user_backchannel|>` — "Brief contentless user utterance such as an acknowledgment, filler, or laugh while the assistant is _playing_." Action: "Continue playback without interrupting while _playing_, or handle as _turn taken_ if emitted while _idle_."
- `<|user_turn_end_eager|>` — "User pauses after a semantically complete utterance." Action: "Close the user segment and speculatively draft a reply."
- `<|user_turn_resumed|>` — "User resumes speaking after an _eager end of turn_ before the turn is committed." Action: "Discard the draft, reopen the user segment, and roll back the reply model state."
- `<|user_turn_end|>` — "User turn is committed after a pause." Action: "Commit the turn and play the reply."
- Background: "User is silent." / "User is speaking." / "Non-user speech or interfering sound while the user is silent." Action: "None."
- Input: `<|asst_playing|>` — "Assistant reply in progress, from first played audio to final audio including brief intra-reply pauses." `<|asst_idle|>` — "No assistant reply in progress." `<|turn_slot|>` — "Fixed placeholder in the turn slot on every chunk after the first. The first chunk instead starts with the initial background token." Action: "–".

The paper adds: "Input tokens are never emitted and trigger no action" [P App. A]. The model card's "Recommended Voice Agent Action" column is the operational version of the same mapping.

### 2.3 Tokenizer-only control tokens and the real 8-token row

The tokenizer's `added_tokens` list contains **14** added special tokens, not 11. The extra three are audio control tokens:

| Token (verbatim) | ID | Status |
|---|---:|---|
| `<|audio_start|>` | 248070 | special token; no meaning in the card/paper |
| `<|audio_end|>` | 248071 | special token; no meaning in the card/paper |
| `<|audio_pad|>` | 248076 | special token; no meaning in the card/paper |

Source: tokenizer.json `added_tokens`; [CFG `audio_start_token_id`, `audio_end_token_id`, `audio_pad_token_id`]. The paper says the backbone vocabulary is extended with "the audio-start and audio-end control tokens alongside the eleven turn and state tokens" [P §2.2]; it does not mention `<|audio_pad|>`. The model card's table also does not list it [MC].

`<|audio_pad|>` is an implementation placeholder, not a semantic turn token. In `streaming_engine.py`:

```python
self._body_ids = [audio_start] + [audio_pad] * self.audio_slots + [audio_end]
mask = [False, False] + [True] * self.audio_slots + [False, False]
```

with `audio_slots = 4` from `chunk_encoder_frames = [35, 39]` [CODE `streaming_engine.py:177-217`]. The four audio embeddings overwrite the four `audio_pad` positions via `audio_masks` [CODE `modeling_fish_atd.py:415-436`]. So the actual 8-token row fed to the backbone is:

```text
[next_token, <|audio_start|>, a_{k,0}, a_{k,1}, a_{k,2}, a_{k,3}, <|audio_end|>, s_k]
```

where the four `a` positions physically hold `<|audio_pad|>` token IDs before the encoder embeddings replace them. The paper's Eq. 1 shows the audio embeddings directly and omits `audio_pad`; if you replicate the model by hand, follow the code, not Eq. 1, or the row will be wrong.

Two practical consequences:

- The 11 turn/state IDs are **not contiguous**: 252221, 252227, 252229, 252230-252237, with reserved gaps (252222-252226, 252228, etc.). Do not build a label map by assuming `252221 + i`.
- The tokenizer has 248,044 base entries plus 4,194 added entries (252,238 total), while `config.json` declares `vocab_size: 252288`; the last 50 IDs are not in the tokenizer's added list. The model card does not discuss this. It does not affect the eight turn IDs, which are all present and resolved correctly by the released code [CFG; tokenizer.json]. Treat the 50-ID gap as an unresolved metadata detail unless you verify the embedding rows.

### 2.4 How the tokens are used in an interaction

The card's example flow [MC]:

1. While the assistant is speaking (`<|asst_playing|>`), the user says "mm-hmm" → `<|user_backchannel|>` → the assistant keeps speaking without interruption. A barge-in with semantic content emits `<|user_turn_taken|>` and stops playback immediately.
2. The user finishes a semantically complete utterance and pauses → `<|user_turn_end_eager|>` → the agent closes the user segment and begins drafting a reply speculatively while holding playback.
3. If the user resumes before confirmation closes ("...at seven, please"), `<|user_turn_resumed|>` discards the draft and rolls back state; if silence holds across the confirmation window, `<|user_turn_end|>` commits the turn and plays the held draft.

The paper's state machine and bridge [P §4.2] add the constraints:

- The client has a **two-chunk aggregator** followed by a **turn state machine**, then a **bridge** that executes agent actions.
- The state machine has three turn states: **no turn**, **in turn**, and **eager pending**.
- From no turn, `turn taken` opens a user turn and moves to in turn; `resumed` maps to user speaking while opening in turn; `backchannel` and `user speaking` pass through while recording user speech since the last turn. An eager/end-of-turn in no turn is suppressed to user silent if no user speech was recorded; otherwise it enters eager pending or emits end of turn.
- From in turn, eager end enters eager pending; end of turn or a sustained silence timeout emits end of turn and returns to no turn; redundant turn taken/backchannel/resumed map to user speaking.
- From eager pending, any user speech emits resumed and returns to in turn; repeated eager maps to user silent; end of turn or elapsed silence across the confirmation window emits end of turn and returns to no turn.
- The bridge stops playback on turn taken, starts a speculative draft on eager end, discards the draft on resumed, plays the draft on end of turn, and ignores backchannel while playing (handling it as turn taken while idle). After each chunk it sends the updated playing/idle state for the next chunk back along the dashed path [P §4.1-4.2, Fig. 4].

The released `decode_chain.py` implements this in more detail, including rules and edge cases [CODE `decode_chain.py:78-227]`:

- **TwoChunkAggregator**: for each event `e`, `S_k(e) = p_{k-1}(e) + p_k(e)`; it emits the highest-scoring eligible event with `S_k(e) >= theta`, opens a cooldown window, and re-arms `eager` after a voice event (`voice_rearm`). If no event fires, the per-chunk argmax passes through when it is a background token; otherwise it is mapped to a background token (`eager`/`turn_end` -> silent; `taken`/`resumed`/`backchannel` -> speaking). The `rule` string records why a stage changed the token.
- **TurnStateMachine**: `k_confirm=2`, `max_silent_chunks=6`, `confirm_extra_chunks=1`; it drops orphan eager/end-of-turn when no user speech was recorded, masks in-turn events, enforces resumed only inside the eager pending window, and commits on end-of-turn or the silence timeout.
- **SessionResetPolicy**: soft reset after 906 chunks (about 290 s) at a quiet pause (6 chunks with no turn and no onset), hard reset at 2,000 chunks (about 10.7 min); the reset carries the latest background token into the first chunk of the new context and clears the KV/recurrent state without closing the session [CODE `decode_chain.py:47-49, 236-283`].

The server adds a thin event layer on top [SRV]:

- one JSON message per 320 ms, with `raw` (model's most likely token), `token` (after the decode chain), `p_eot` (eager + turn_end), `p_speak`, `ms`, and `events`;
- `turn_start` (`how`: `taken` or `recovered`), `eager`, `resumed`, `turn_end` (`trigger`: `model`, `derived`, or `timeout`), and `context_reset`;
- a `backchannel` while `playing` is on is no event; while it is off, it starts a turn (`how: recovered_bc`);
- `turn_end` with `trigger: derived` is "an eager end that was not taken back for 1 s"; `timeout` is "1.9 s without speech after an unfinished thought";
- `context_reset` after 290 s at a quiet moment.

This is the deployment contract: the model's raw token is not the agent action. The card's and paper's headline F1 numbers are for the **deployed decode chain**, except where the table explicitly shows raw argmax [P §5.2, Table 2].

### 2.5 What the vocabulary does not contain

This is as important as the vocabulary itself:

- **No explicit overlap / both-speaking token.** `background_third_party` is defined only for "non-user speech or interfering sound while the user is silent." The paper says it "never changes the turn" [P §2.3]. There is no documented token for "user and third party both speaking" or for assistant/user overlap. The model sees the user channel plus the assistant-state flag; it is not documented to resolve speaker overlap in the user channel.
- **No separate non-verbal/reaction class.** Laughter is an example of `backchannel`; there is no `laugh`, `sigh`, `sympathy`, or `aside` token. The model card says "Brief contentless user utterance (acknowledgment, filler, laugh)" [MC]; the paper says "such as an acknowledgment, filler, or laugh" [P Table 9]. That is a coarse backchannel class, not a reaction taxonomy.
- **No uncertain/abstain token.** The three background tokens are "no transition" states, not "I don't know." There is no documented low-confidence/unknown option; the deployment relies on thresholds, cooldowns, and the state machine.
- **No semantic/transcript input.** The model sees only the user's audio and the binary assistant state. It does not see the assistant's text, the user's transcript, or a dialogue act label. "Semantic completeness" is inferred acoustically/prosodically and from context, not verified against text.
- **No speaker identity.** The input channel is assumed to be the user. There is no token for "this is someone other than the user" except `third_party` while the user is silent.
- **No explicit barge-in intensity/overlap duration.** `turn taken` is a class, not a graded overlap measure. The state machine and bridge provide timing, but the model does not output "how much overlap" or "how confident the barge-in is."
- **No formal definitions of "contentless," "brief," "semantically complete," or "pause."** The paper gives examples and contrasts, but no annotation guideline, duration threshold, or operational criterion [P §2.3-2.4, App. A]. The training data is described only as "dual-channel conversational data" [P §3]; no dataset, annotation schema, or class balance is published in the paper/model card.

These gaps matter for design: the vocabulary is a good starting point, but it is not a complete dialogue-act taxonomy, and its key distinctions are learned judgments whose annotation criteria are not public.

---

## 3. End-of-turn, backchannel, interruption, and listener-reaction semantics

### 3.1 The definitions, side by side

From the paper and model card:

- **Eager end of turn** — emitted "at the first silent chunk after a semantically complete utterance"; it reflects semantic completeness alone and leaves to the downstream reply model whether the utterance warrants a reply. A pause after a complete utterance therefore triggers eager end even if the user later continues [P §2.4; MC].
- **End of turn** — emitted "at the close of a short confirmation window of silence," or after a longer silence timeout for an incomplete utterance. It commits the turn and plays the reply [P §2.4; MC].
- **Resumed** — emitted "whenever the user speaks again before that window closes." It discards the draft, reopens the user segment, and rolls back the reply model state [P §2.4; MC].
- **Backchannel** — "a contentless utterance while the assistant is playing," e.g. an acknowledgment, filler, or laugh; playback continues. While idle, a backchannel is handled as turn taken [P §2.3; MC; P Table 9].
- **Turn taken** — "opens a user turn when the user speaks with semantic content under any assistant state, or gives a contentless utterance such as an acknowledgment or filler while the assistant is idle." It signals stop playback and listen [P §2.3; MC; P Table 9].
- **Third party** — "non-user sound such as interfering voices or isolated background sounds while the user is silent"; it never changes the turn [P §2.3; MC].

The state-dependent mapping is the crux:

| Situation | Token | Effect |
|---|---|---|
| Assistant playing, user contentless "mm-hm" | backchannel | ignore; keep playing |
| Assistant playing, user contentful interruption | turn taken | stop playback, cancel draft, open user segment |
| Assistant idle, user contentless "mm-hm" | backchannel -> handled as turn taken | start/take the turn |
| Assistant idle, user contentful speech | turn taken | start/take the turn |
| User pauses after complete utterance | eager end | close segment, draft speculatively, hold playback |
| User resumes before commit | resumed | discard draft, reopen, roll back |
| Silence holds through confirmation | end | commit, play draft/reply |
| Non-user sound while user silent | third party | no turn change; advance silence counters |

Source: [MC table; P §2.3-2.4, Table 9; CODE `decode_chain.py:38-44, 140-227`].

### 3.2 How the distinction is made — and how it is not

The distinction is made by a **single 8-way audio classifier** conditioned on a binary assistant-state token. There is no separate VAD, ASR, prosody feature extractor, content classifier, or reaction detector in the released model. The model is trained in three stages [P §3]:

1. Stage 1: train only the audio encoder's two-layer output projection for audio-text alignment; encoder and backbone frozen.
2. Stage 2: unfreeze the causal audio encoder and projection for speech understanding; backbone frozen.
3. Stage 3: jointly train the encoder, projection, and backbone for turn detection on dual-channel conversational data, with cross-entropy over the extended vocabulary at the assistant-state position of each supervised chunk [P §3.1].

The model therefore learns whatever acoustic/semantic cues map to "contentless" vs "contentful" and "complete" vs "incomplete" in its training data. The paper does not disclose:

- the training data sources, size, or speaker/channel setup (only "dual-channel conversational data");
- the annotation protocol or how "contentless" / "semantically complete" / "brief" were operationalized;
- class balances, confusion matrices, or ablations isolating contentfulness vs completeness;
- whether laughter, sympathy, asides, or non-verbal sounds were separately annotated or all collapsed into backchannel/background.

The paper says reference events were "annotated under the same criteria used for training" but does not publish those criteria [P §5.1]. This is a significant reproducibility gap for anyone hoping to copy the taxonomy: the labels are named precisely, but the operational definitions are not in the public document.

The decode chain adds a second layer of interpretation. The model may emit raw events outside valid sequences; the aggregator/state machine rewrites, masks, or drops them. For example:

- an eager/end-of-turn with no recorded user speech is dropped or mapped to silent;
- redundant turn taken/backchannel/resumed while in turn maps to user speaking;
- resumed is only honored inside the eager pending window; outside it, the state machine suppresses/rewrites it. This is why deployed-chain resumed F1 drops from 85.9% (raw argmax) to 80.3% [P §5.2].
- a sustained silence timeout commits after 6 chunks (1.92 s) without speech, even if the model has not emitted end of turn.

So the deployed behavior is a joint model + grammar + policy, not a pure reading of the model's argmax. If you build a tiny decision model, you need the same separation: the model scores, the state machine owns valid transitions and timeouts.

### 3.3 Evidence, and its limits

Standalone English, 13.7-hour internal real-conversation test set, deployed chain vs raw argmax [P §5.2, Table 2]:

| Event | Raw argmax P/R/F1 | Deployed chain P/R/F1 |
|---|---|---|
| End of turn | 82.0 / 92.1 / 86.8 | 91.3 / 93.8 / 92.5 |
| Eager end of turn | 84.2 / 89.7 / 86.9 | 91.1 / 90.3 / 90.7 |
| Resumed | 87.5 / 84.4 / 85.9 | 80.3 / 80.3 / 80.3 |
| Turn taken | 88.0 / 83.4 / 85.6 | 90.6 / 82.5 / 86.4 |
| Backchannel | 92.5 / 90.4 / 91.5 | 96.2 / 88.6 / 92.3 |

The decode chain improves EOT precision by 9.3 points (to 91.3) and improves F1 for four of five events, but resumed F1 falls because the state machine restricts resumed to the active eager confirmation window. A missed or false eager also penalizes resumed [P §5.2].

Multilingual, 85.8-hour internal test, deployed-chain event F1 [P §5.2, Table 3]:

| Language | End of turn | Eager end | Resumed | Turn taken | Backchannel |
|---|---:|---:|---:|---:|---:|
| Chinese | 90.6 | 90.6 | 75.0 | 86.7 | 79.5 |
| English | 92.8 | 92.2 | 79.8 | 89.1 | 85.8 |
| French | 87.9 | 89.0 | 75.3 | 85.5 | 75.0 |
| German | 91.3 | 90.1 | 77.4 | 87.5 | 75.1 |
| Italian | 85.3 | 86.4 | 72.9 | 83.1 | 71.3 |
| Japanese | 90.8 | 89.1 | 74.4 | 82.2 | 84.4 |
| Korean | 90.7 | 89.2 | 73.8 | 86.9 | 84.8 |
| Portuguese | 88.6 | 88.8 | 75.7 | 86.6 | 67.2 |
| Russian | 89.4 | 88.7 | 74.1 | 86.9 | 82.8 |
| Spanish | 88.7 | 88.7 | 75.2 | 85.2 | 79.2 |

The weakest classes are resumed (72.9-79.8) and backchannel (67.2-85.8), with Portuguese/Italian backchannel lowest. This is consistent with the state-machine coupling for resumed and with the inherent difficulty of contentless reactions across languages. It is not evidence that the model cannot separate backchannel from barge-in; it is evidence that the backchannel class is the least stable across languages and that the deployed grammar trades resumed recall for valid sequences.

Background robustness, 3.1-hour internal set, closed-loop detector-only replay; missed turn ends (% of reference turn ends with no end of turn before the user speaks again) [P §5.5, Table 8]:

| Background | Clean | +20 dB | +10 dB | +5 dB | 0 dB | -5 dB | -10 dB | -20 dBFS | -15 dBFS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CHiME-3 (4 classes) | 11.7 | 13.1 | 13.3 | 14.8 | 18.1 | 26.7 | 44.7 | 26.9 | 41.6 |
| EigenScape (8 classes) | 11.7 | 12.4 | 13.1 | 14.0 | 16.8 | 23.4 | 38.9 | 23.7 | 35.7 |
| Continuous talker | 11.7 | 12.4 | 13.1 | 12.7 | 13.6 | 15.1 | 17.6 | 14.8 | 17.5 |
| Music (MTG-Jamendo) | 11.7 | 13.2 | 12.8 | 13.3 | 16.3 | 20.5 | 30.8 | 21.0 | 33.0 |

The model remains usable down to -10 dB SNR for continuous talker/music, but missed turn ends roughly triple to quadruple under competing speech/music at -10 dB. The third-party token does not eliminate missed turns when the user is also speaking or when the background is speech-like.

Cascade numbers, for context only (not ATD alone):

- Full-Duplex-Bench v1.5, cascaded ATD + Thinker (with confirmation-window semantic pause verification) + Drama 3, local H200s: interruption Respond 0.81 with Resume 0.13; backchannel Respond 0.04 / Resume 0.94; third-person 0.01 / 0.95; background 0.11 / 0.86 [MC; P §5.3, Table 4].
- Cekura turn-bench public set, quiet: pause handling 78.6, turn taking 100.0, overall 89.3, latency p50 1,068 ms; six-condition mean 78.4 / 73.4 / 98.6 / 88.5, latency p50 1,082 ms [MC; P §5.4, Tables 6-7].
- The cascade uses three H200s (ATD, Thinker, Drama 3), opens every session with the silent preroll, and runs a concurrent semantic pause-verification pass on the Thinker when a reply starts; if verification judges the utterance incomplete, it holds playback while keeping the assistant state idle, and plays if silence persists or discards if the user resumes [P App. B].

These are internal, author-reported, cascade-level numbers. There is no independent replication in the public material. The open-weight evaluation package uses a different TTS (S2-Pro) and the hosted API uses a 160 ms turn detector and its own TTS, so the numbers are not a single consistent system [EVAL].

### 3.4 What this means for reaction vs interrupt

- The model does distinguish a contentless backchannel from a contentful turn-taking event, but the distinction is learned and state-dependent. It is not a rule based on duration, loudness, or a separate content classifier. The paper gives no operational threshold for "brief" or "contentless."
- It does **not** document a separate non-verbal reaction class. Laughter is an example of backchannel. If your product needs to treat a laugh, a sigh, a sympathetic "mm-hm," and a contentful interruption differently, Fish's vocabulary is coarser than that requirement. You would need an additional class or a separate model.
- It stages barge-in: the paper's Appendix B says ATD often emits `user speaking` on the opening one or two chunks before enough lexical content arrives to emit `turn taken`; the bridge starts the new user audio segment from the first contiguous `user speaking` chunk rather than the `turn taken` chunk, excluding third-party chunks, to avoid clipping the opening words [P App. B]. This is a practical two-stage signal: activity first, intent later. For a barge-in, you can start capture/routing early but delay the hard stop until the intent evidence accumulates.
- The backchannel-vs-turn-taken decision depends on assistant state. The same "mm-hm" is a backchannel while the assistant is playing and a turn start while idle. For barge-in (which by definition happens while playing), the backchannel case is the relevant one; for EOU (idle), the "contentless while idle -> turn taken" rule matters.
- The model's resolution is 320 ms per chunk, with a two-chunk aggregator and a confirmation window. Very short reactions (one chunk) may be smoothed over or delayed; the state machine's 3-chunk confirmation and 6-chunk silence timeout shape when a tentative decision becomes commit. There is no documented sub-chunk reaction detection.

---

## 4. Architecture and decision emission

### 4.1 Audio frontend

- 16 kHz mono user-channel PCM, float32 in [-1, 1], no peak normalization [MC; CODE `streaming_engine.py` docstring / `audio_mel.py`].
- 128-bin continuous log-mel: `n_fft=400` (25 ms window), `hop_length=160` (10 ms), `center=false`, Slaney mel, 0-8 kHz, fixed floor (`-6.558402478694916`) and affine normalization (`norm_offset=4.0`, `norm_scale=4.0`) [CFG `mel_calibration`; CODE `audio_mel.py:20-29, 110-160`].
- No per-utterance gain normalization; absolute loudness cues are preserved to distinguish user speech, silence, and distant background [P §2.1].
- 300-frame window = 3.0 s: 2.68 s preceding context + 0.32 s new chunk. Each chunk is 32 mel frames (320 ms at 10 ms hop); chunk `k` covers frames `[32k, 32(k+1))` and becomes final 15 ms after the chunk ends (the 25 ms window overhangs the 10 ms hop by 240 samples) [CODE `audio_mel.py:20-48`; P §2.1, §4.1].

This is a deliberately simple, fixed-scale frontend. It does not use per-utterance normalization or a learned frontend; the model relies on absolute level and spectral shape. That is an architectural choice with a trade-off: it preserves loudness cues but may be sensitive to mic gain/echo/channel conditions.

### 4.2 Causal audio encoder

- 0.6B-parameter causal streaming encoder [P §2, MC].
- 3-stage stride-2 Conv2d stack with `downsample_hidden_size=480`, 8x total downsampling to one frame per 80 ms [CFG `audio_encoder_config`; CODE `audio_encoder_fish_atd.py:371-416`].
- 32 causal Transformer layers, `d_model=1280`, 20 attention heads, FFN 5,120, GELU, RoPE `rope_base=10000`, past-only sliding window `[255, 0]`, `attention_segment_mode="sample"`, `n_window=50`, `n_window_infer=800`, `conv_block_limit=500`, `max_source_positions=32000` [CFG; CODE].
- 2-layer projection 1280 -> 2560 (`proj1`, `proj2`) after a final LayerNorm [CFG; CODE `audio_encoder_fish_atd.py:413-416, 469-471`].
- The encoder processes the 300-frame window; only the final 4 output frames (`chunk_encoder_frames=[35, 39]`, i.e. frames 35, 36, 37, 38) are passed to the backbone as the four audio embeddings. Earlier frames are local context inside the encoder. Once appended, the embeddings are fixed in the backbone history; past chunks are not re-encoded [P §2.1; CFG; CODE `streaming_engine.py:177-187`].
- The audio encoder is causal/streaming: the past-only window and the fixed 300-frame context allow incremental chunks. The production serving engine keeps the audio encoder output for the current chunk and the backbone cache for the rest.

### 4.3 Hybrid backbone

- Initialized from Qwen3.5-4B: 32 dense layers, hidden 2,560, intermediate 9,216, vocab 252,288, tied input/output embeddings, max position 262,144 [CFG `text_config`; P §2.2; MC].
- Eight blocks, each with three Gated DeltaNet linear-attention layers and one gated full-attention layer: 24 Gated DeltaNet + 8 full-attention layers [P §2.2; CFG `layer_types`; MC].
- Full attention: GQA 16 Q heads / 4 KV heads, `head_dim=256`, output gate, QK-norm, partial RoPE (factor 0.25, `rope_theta=1e7`) [CFG; MC].
- Gated DeltaNet: 16 key heads / 32 value heads, `head_dim=128`, short conv kernel 4, FP32 recurrent state (`mamba_ssm_dtype=float32`) [CFG; MC].
- KV cache grows only in the 8 full-attention layers; the 24 DeltaNet layers keep a constant-size recurrent state. Session memory therefore grows with context length only through the eight full-attention layers, which retain exact access to the entire context [P §2.2; MC].
- The backbone keeps the LM's tied embeddings and extends the vocabulary with the audio control tokens and the 11 turn/state tokens [P §2.2].

This hybrid design is what makes long contexts feasible at streaming speeds: cheap linear recurrence for most of the history, plus a small number of full-attention layers for exact retrieval. It is also why the production serving engine can keep hundreds of sessions resident with a bounded KV pool.

### 4.4 Chunk format, readout, and the streaming step

The released step, in order [CODE `streaming_engine.py:295-357`]:

1. Append the new PCM to the continuous mel extractor; take the 300-frame history window for the current engine chunk.
2. Build the 8-token row: `[next_token, audio_start, audio_pad×4, audio_end, state]`, where `next_token` is the initial background token on chunk 0 and `<|turn_slot|>` afterwards; `state` is `<|asst_playing|>` or `<|asst_idle|>`.
3. Build boolean audio masks for the four audio embedding slots (positions 2-5) and run the audio encoder on the 300-frame window; take frames 35:39 as the four embeddings.
4. Replace the embedding rows at the masked positions with the audio embeddings (`model.embed`), leaving the token embeddings for the rest.
5. Run the backbone with the persistent cache, `use_cache=True`, `logits_to_keep=1`; take the last position's hidden state.
6. Apply the tied LM head to the last position -> full 252,288-way logits.
7. Slice the eight turn IDs, take softmax over those eight, round to 5 decimals, and argmax -> raw token. Also record the full-vocabulary argmax for debugging (`full_tok`), which is usually not a turn token.
8. Set `next_token = <|turn_slot|>` for the next chunk; increment engine/context counters; apply preroll/reset logic as needed.

The model's `forward` returns logits for the last position only (`logits_to_keep=1`), so the full-vocabulary computation is one row per chunk, not a sequence. The constrained 8-way softmax is over the sliced logits; mathematically this is the same as restricting the softmax to `T` in Eq. 2, but the implementation pays for the full LM head row.

`model.generate()` raises `NotImplementedError`; the intended path is incremental chunk prefills. The quickstart demonstrates the reference engine and a fixture-based verification on an 8.58 s sample (26 chunks) with a 4-chunk preroll [MC Quickstart; CODE `quickstart.py`].

### 4.5 Decode chain: aggregator, state machine, bridge, resets

The released chain [CODE `decode_chain.py`] is the piece that turns per-chunk probabilities into valid event sequences and agent actions:

**Two-chunk aggregator.** For each event `e`, `S_k(e) = p_{k-1}(e) + p_k(e)`. If `S_k(e) >= theta` and the event is not already open, it is a candidate; the highest-scoring candidate wins. `theta=0.6` for events, `theta_ev=0.2` for an event already open during its cooldown, `tol=2` chunks, and `voice_rearm=[eager]`. A voice event re-arms other events after the cooldown. If no event fires, the raw argmax passes through if it is a background token; otherwise it is mapped to the corresponding background token. The `rule` string reports `aggregator_fired` or `aggregator_suppressed` [CODE `decode_chain.py:78-137`].

**Turn state machine.** States: no turn, in turn, eager pending. Parameters: `k_confirm=2`, `max_silent_chunks=6`, `confirm_extra_chunks=1`. It:

- opens a turn on `turn taken`; treats `resumed` as speech while opening a turn;
- drops orphan eager/end-of-turn when no user speech was recorded;
- on eager, enters eager pending; on end-of-turn, commits and returns to no turn;
- in eager pending, any user speech emits resumed and returns to in turn; repeated eager maps to silent; end-of-turn or the confirmation window (2+1 chunks) commits;
- in in-turn, end-of-turn or a 6-chunk silence timeout commits; redundant turn taken/backchannel/resumed maps to speaking;
- returns a token plus a rule string (e.g. `orphan_eager_dropped`, `duplicate_eager_masked`, `eager_confirm_turn_end`, `silence_timeout_turn_end`, `in_turn_event_masked`, `resumed_on_no_turn_as_speak`) [CODE `decode_chain.py:140-227`].

**Session reset.** Soft reset after 906 chunks (about 290 s) when there has been no turn and no onset for 6 quiet chunks; hard reset at 2,000 chunks (about 10.7 min). The reset carries the latest background token into the first chunk of the new context, clears the KV/recurrent state, and keeps the audio clock; if no quiet pause occurs before the cap, the hard reset fires at the cap [CODE `decode_chain.py:47-49, 236-283`; P §4.1].

**Bridge.** Executes the agent actions: stop playback on turn taken; start a speculative draft on eager; discard on resumed; play on end; ignore backchannel while playing; handle backchannel as turn taken while idle. It sends the updated assistant state for the next chunk. The server layer adds the public event names and the `derived`/`timeout` triggers [SRV; P §4.2].

The decode chain is also where the timing budget lives: the aggregator needs the previous chunk (up to one chunk of latency), the state machine's confirmation window is 3 chunks after eager (about 0.96 s), and the silence timeout is 6 chunks (1.92 s) for incomplete utterances. These are policy delays on top of the model's per-chunk compute.

### 4.6 Decision emission: per window vs per token, and the timing budget

- **One decision per 320 ms window.** The model outputs one 8-way distribution per chunk. The "8 tokens/chunk" phrase in the card refers to the 8-token input row (turn slot + audio control + 4 embeddings + audio end + state), not eight output decisions. The nominal output rate is 3.125 chunks/s, or 25 decision opportunities/s, but the deployed chain emits events only when its thresholds/state machine fires.
- **Not autoregressive.** There is no token-by-token decoding loop, no sampling, and no feedback of the model's previous prediction into the input (after the first chunk). The turn slot is a fixed placeholder. This is a deliberate design choice for deterministic, low-overhead streaming.
- **Raw vs deployed.** The raw per-chunk argmax can fire on a single chunk. The deployed chain smooths over two chunks, enforces cooldowns, and runs the state machine. The paper reports the difference explicitly (Table 2). For a tiny model, the choice between raw and smoothed decisions is a precision/latency trade-off; it should be tuned to the cost of false events, not to chunk accuracy.
- **Timing.** Mel features for chunk `k` are final 15 ms after the chunk ends. The model's per-chunk compute is separate from the decision latency: the production engine reports 7.5 ms median per-chunk loopback for one session (including queuing) and 55.3 ms for the unoptimized BF16 reference; the decode chain adds up to one chunk of aggregation, up to 3 chunks (0.96 s) of confirmation after eager, and up to 6 chunks (1.92 s) of silence timeout for commit. The server's per-chunk `ms` is compute/queue time, not end-to-end reply onset [P §4.1-4.3; SRV; CODE].
- **Real-time budget.** 320 ms per chunk. The 640-session soak had zero chunks over 320 ms, worst-case 138.3 ms, p99 53.3 ms under aged-KV churn. But that is the internal engine on an H200 with batched rounds/CUDA graphs. The server README warns that next to a busy language model, some chunks can take longer than 320 ms; keep the turn detector away from a busy LM or budget a watchdog [SRV]. For our single-consumer-GPU plane, co-location with chat/TTS is the relevant risk, not the H200 number.

---

## 5. Size, quantizations, and latency

### 5.1 Parameters and storage

- Total: **4,864,492,416** parameters (4.86B) across **951 BF16 tensors**, about **9.73 GB** [MC; HF model card metadata]. The model card describes "0.6B causal audio encoder + 4B hybrid backbone"; the HF page says "5B params," BF16, 9.75 GB repo [MC; HF tree].
- Files: `model-00001-of-00002.safetensors` (5.36 GB) and `model-00002-of-00002.safetensors` (4.37 GB), plus `model.safetensors.index.json` (951 tensors) [HF tree].
- The audio encoder is 0.6B; the backbone is 4B. The config declares 32 text layers, hidden 2,560, FFN 9,216, vocab 252,288, tied embeddings [CFG].
- The model card's quickstart says about 9.3 GiB VRAM allocated in BF16 for one model instance, tested on an H200 [MC].

### 5.2 GPU footprint

- Model card: CUDA GPU with BF16 support; about 9.3 GiB VRAM for one model instance; works with PyTorch SDPA; flash-attn/flash-linear-attention/causal-conv1d optional [MC].
- `atd_server`: one CUDA GPU with BF16 support: 10 GB memory plus 0.7 GB per call; example `--max-sessions 12`; one B200 keeps up with 12 calls in real time, also when the speech model shares it. Keep the turn detector away from a busy language model: next to one, some chunks take longer than 320 ms [SRV].
- Production engine: BF16 weights, FP32 persistent Gated DeltaNet recurrent states, on-demand dynamic FP8 KV cache allocated in 64-chunk blocks up to 2,000 chunks, whole-round CUDA graphs for batch sizes up to 64, fused kernels, split-KV full attention over FP8 queries/KV [P §4.1; MC].
- KV pool capacity: up to 383 sessions if all grow to the full 2,000-chunk cap at once; 640 concurrent sessions when start ages are staggered across the lifecycle, averaging 1,000 chunks in the soak [P §4.3].
- Power/compute in the soak: 100% CUDA graph replay, 87% median GPU utilization, 677 W mean power out of 700 W TDP, zero errors, worst-case chunk 138.3 ms [P §4.3].

These are serving-engine figures, not a single-model memory benchmark. The 10 GB + 0.7 GB/call is the server's operational rule of thumb; the 9.3 GiB is one model instance in BF16. Actual usage depends on context length, batching, KV quantization, and whether the speech model shares the GPU.

### 5.3 Measured latency and concurrency

Per-chunk loopback latency (log-mel send to result receipt, including queuing) on 1x H200, real-time 320 ms rate [MC; P §4.3, Table 1]:

| Concurrent sessions | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|
| 1 | 7.5 | 8.0 | 8.2 |
| 64 | 8.9 | 12.2 | 13.0 |
| 128 | 10.1 | 13.7 | 14.6 |
| 256 | 11.7 | 15.2 | 16.3 |
| 400 | 13.7 | 18.6 | 20.7 |
| 640 | 20.7 | 27.7 | 31.8 |
| 640 (10-min aged-KV churn) | 31.7 | 46.9 | 53.3 |

Additional results [P §4.3]:

- Single session: 7.5 ms median vs 55.3 ms for an unoptimized BF16 reference on the same GPU (7.4x speedup).
- 10-minute soak at 640 sessions, contexts uniformly up to the 2,000-chunk cap, sessions closing/reopening: zero errors, worst-case chunk 138.3 ms, 100% CUDA graph replay, 87% median GPU utilization, 677 W mean power / 700 W TDP.
- Fidelity: event-level precision/recall within 0.15 percentage points of the single-session BF16 reference for raw argmax and the deployed chain; at most 0.15% chunk-level top-token disagreement; pairwise disagreement across 1/64/full-set runs at most 0.16%; against BF16 KV, at most 0.10% in the first 500 chunks and 0.27% in the final 500 at the 2,000-chunk cap.
- The reference `streaming_engine.py` is a self-contained single-session PyTorch/HF BF16 implementation at about 55.3 ms median per chunk on 1x H200; the headline 7.5/53.3 ms numbers are the internal multi-session engine [MC; P §4.3].

Caveats: these are authors' internal measurements on H200 with precomputed log-mel features and assistant-state tokens, loopback at the real-time rate, session arrivals uniformly random in the 320 ms interval, and a serving engine with resident sessions, batching, CUDA graphs, and FP8 KV. They are not the reference implementation, not end-to-end reply latency, and not measured on a consumer GPU or with a co-located chat/TTS stack. The 138.3 ms worst case is still under 320 ms, but tail behavior under your load is what matters.

### 5.4 Quantizations and available derivatives

- Official release: BF16 safetensors only, 9.75 GB. There is no official FP8/INT4/GGUF checkpoint in the model repo. The FP8 mentioned in the paper is the **KV cache**, not the weights; weights stay BF16 [P §4.1; MC; HF tree].
- The model card's "Quantizations" link reports two models; the HF API currently lists three community derivatives, none published by Fish Audio as official quantized checkpoints [HF]:
  - `Jmica/Fish-Realtime1-Mini-ATD-GGUF-audiocpp` — GGUF Q8_0, 6.38 GB, audio.cpp [HF tree].
  - `nocooo/realtime1-mini-atd-mlx-8bit` — MLX 8-bit safetensors, 5.09 GB, Apple Silicon [HF tree].
  - `abhinand/Fish-Realtime1-Mini-ATD-INT4-Sparse` — INT4 sparse PyTorch `.pt`, 3.15 GB [HF tree].
- These derivatives are not official, not tested by me, and their fidelity/latency is unknown. They may carry the same FACL license (the tree listing shows a LICENSE file), but verify each repo's terms before use. The card's "2 models" count vs the API's 3 is a minor metadata inconsistency, likely stale or filter-related.

For our context: the full BF16 model is about 9.7 GB, which is large for a consumer GPU alongside chat/TTS. A tiny decision model (Jev-Tiny Q8 at ~1.4 GB) is a different regime. If a similar architecture were deployed locally, quantization would matter for weight memory, but the published derivatives are not evidence of quality; the BF16 reference is the fidelity baseline.

---

## 6. License and weights availability

### 6.1 License

- **Weights:** Fish Audio Community License Agreement (FACL) Version 1.1, last updated December 11, 2026; Copyright © 39 AI, Inc. [LIC; MC].
- **Accompanying inference code:** Apache-2.0. The model card says so; released Python files carry `SPDX-License-Identifier: Apache-2.0` [MC; CODE `decode_chain.py:1`, `streaming_engine.py:1`, `audio_mel.py:1`].
- **FACL v1.1 summary** [LIC]:
  - Research and non-commercial use: free, royalty-free, non-exclusive, worldwide, non-transferable, non-sublicensable, revocable license to use, reproduce, distribute, modify, and create derivative works.
  - Commercial use: free while your Annual Revenue (you + affiliates, all sources, trailing 12 months) is below USD 500,000. At or above the threshold, a separate written license from Fish Audio is required. If you cross the threshold, notify Fish Audio within 30 days; the existing license continues for a 90-day transition period, then a separate license is required. If revenue later falls below the threshold, the community license applies again.
  - Hosted Service: no license is granted under FACL for offering a Hosted Service, regardless of purpose or revenue; a separate written license is required. "Hosted Service" is defined broadly to include making the materials available to third parties for inference, and explicitly includes "turn detection" among the tasks (audio understanding, speech reasoning, transcription, turn detection, speech/audio generation) [LIC §III(c)].
  - Exceptions to Hosted Service: operating internally as a component of your own end-user application/product (e.g. a customer-support voice agent you design and control); a production/consulting service where you operate the model, direct each run, and deliver only finished output to a client without giving the client self-serve/automated access; and a free, non-commercial research/demonstration service that is not monetized and not offered as a production service/API [LIC §III(c)].
  - Attribution: if you distribute the materials or a derivative, or a product/service that uses any portion, provide a copy of the agreement and retain a Notice with the specified attribution; prominently display "Built with Fish Audio" on a related website, UI, blogpost, about page, or product documentation [LIC §IV(a)].
  - Restrictions: no voice cloning/imitation without consent; no impersonation/deception/robocall violations; no sexual content involving minors or real-person voices without consent; no removing/disabling watermarks/provenance signals; no using the materials/outputs to create/train/distill/improve any foundational generative AI model or any speech/audio/voice/multimodal understanding, reasoning, turn-detection, or generation model, **excluding the Models or Derivative Works** [LIC §IV(b)]. This last clause is important: derivative works of ATD are allowed, but using ATD outputs to train a different turn-detection/understanding model is restricted.
  - IP: you own your derivative works and outputs (to the extent permitted by law); no trademark license; litigation/claims by you against Fish Audio terminate the license; Fish Audio may terminate for breach after a 30-day cure window if curable [LIC §IV].
- This is a summary, not legal advice. For any commercial or hosted deployment, get legal review and read the full LICENSE/NOTICE.

### 6.2 Weights availability

- Public HF repo: `fishaudio/realtime1-mini-atd`, initial release commit `86d58f08907d3c9f304eff936109f586516fb2d2`, 9.75 GB, two BF16 safetensors shards, config, tokenizer, modeling code, examples, LICENSE/NOTICE/SHA256SUMS [HF tree].
- The quickstart uses `hf download fishaudio/realtime1-mini-atd --local-dir ./realtime1-mini-atd`; the card presents the weights as openly downloadable [MC]. I did not test gated access; the repo/page does not indicate a gated release in the material I read.
- The repo includes the inference code (`modeling_fish_atd.py`, `configuration_fish_atd.py`, `audio_encoder_fish_atd.py`, `audio_mel.py`, `streaming_engine.py`, `decode_chain.py`, `quickstart.py`, `requirements.txt`), Apache-2.0, plus the FACL-licensed weights [HF tree; CODE].
- Community derivatives are listed in §5.4. They are not official Fish Audio releases; check each repo's license and tokenizer/config compatibility before use.

---

## 7. Reported performance: what the numbers do and do not show

### 7.1 Standalone event detection

The table in §3.3 is the core: English 13.7-hour internal test, deployed chain vs raw argmax; multilingual 85.8-hour internal test. Key caveats:

- The test sets are internal, not public; there is no public leaderboard or independent replication.
- The scoring is event-level P/R/F1 with tolerance windows: [-1,+6] chunks ([-0.32,+1.92] s) for turn taken, backchannel, and end of turn; [-1,+2] chunks ([-0.32,+0.64] s) for eager end and resumed. Duplicate emissions inside an already matched window, or outside unannotated ambiguous speech spans, count as false positives. Per-chunk accuracy is explicitly avoided because most chunks are background [P §5.1].
- Open-loop replay uses the recorded assistant channel for the state token; closed-loop uses the system's own decisions. The standalone tables are open-loop; the cascade benchmarks are closed-loop [P §5.1].
- The deployed chain's numbers include the aggregator/state machine, not just the model. Raw argmax is shown for comparison. Any claim about "the model" should say which decoding mode.

### 7.2 Cascade benchmarks

- Full-Duplex-Bench v1.5: ATD cascade 0.81 interruption Respond / 0.13 Resume; backchannel 0.04 / 0.94; third-person 0.01 / 0.95; background 0.11 / 0.86. Baselines include Gemini 3.1 Live, Realtime-Venus-Audio, Qwen-Audio-3.1-Realtime, GPT-Realtime-2, GPT-Realtime 2.1, Higgs Realtime 1.5, MOSS-Live-1.1, Gemini 4 Live. The ATD cascade uses Thinker + Drama 3 and a semantic pause verifier; the commercial API rows include network RTT and default turn-detection settings [P §5.3, Tables 4-5; MC].
- Cekura turn-bench: public set, quiet condition 78.6 pause handling / 100.0 turn taking / 89.3 overall / 1,068 ms p50; six-condition mean 78.4 / 73.4 / 98.6 / 88.5, p50 1,082 ms. The six conditions are quiet, 8 kHz G.711 telephone, 20 dB and 10 dB SNR noise, far-field reverb, and 60 ms dropouts every 500 ms. The "strict pause" column counts late replies overlapping caller resumption as false alarms; the standard scorer credits a pause if no agent speech starts before resumption, even if a delayed reply overlaps [P §5.4, App. B; MC].
- Background robustness: §3.3 table. The detector-only replay uses a deterministic playback-state simulator, not a live cascade, so reply timing is held constant across conditions [P §5.5, App. B].

What these do not show:

- They do not isolate ATD's contribution from the Thinker, TTS, semantic pause verifier, or serving stack.
- They are not measured on our hardware, mic, language, or conversation distribution.
- They are not a substitute for our own cost-weighted evaluation; the benchmarks use different actions (respond/resume, pause handling, take-over rate) and different error costs.
- The hosted API is a different turn detector (160 ms) and TTS; the open-weight eval package uses S2-Pro, while the paper's cascade uses Drama 3. Do not compare numbers across those systems [EVAL].

---

## 8. Sources, reproducibility, and open questions

### 8.1 Sources

Primary:

- Model card: https://huggingface.co/fishaudio/realtime1-mini-atd
- Model files/tree: https://huggingface.co/fishaudio/realtime1-mini-atd/tree/main
- Technical report: https://arxiv.org/abs/2612.21921 ; HTML: https://arxiv.org/html/2612.21921
- License: https://huggingface.co/fishaudio/realtime1-mini-atd/blob/main/LICENSE
- Inference code: same repo, `modeling_fish_atd.py`, `configuration_fish_atd.py`, `audio_encoder_fish_atd.py`, `audio_mel.py`, `streaming_engine.py`, `decode_chain.py`, `quickstart.py`, `config.json`, `tokenizer.json`
- Turn-detection server: https://github.com/fishaudio/fish-realtime/blob/main/realtime/atd_server/README.md
- Open-weight interaction eval: https://github.com/fishaudio/fish-realtime/blob/main/evals/duplex_interaction/README.md
- Fish Realtime repo: https://github.com/fishaudio/fish-realtime

Community derivatives (for §5.4): `Jmica/Fish-Realtime1-Mini-ATD-GGUF-audiocpp`, `nocooo/realtime1-mini-atd-mlx-8bit`, `abhinand/Fish-Realtime1-Mini-ATD-INT4-Sparse` on Hugging Face.

### 8.2 Reproducibility notes

- Snapshot: model repo initial release commit `86d58f08907d3c9f304eff936109f586516fb2d2`; paper arXiv:2612.21921v1 (submitted 2026-12-14). Code line numbers refer to that snapshot.
- The model card and paper were read in full; the repo's `config.json`, `modeling_fish_atd.py`, `audio_encoder_fish_atd.py`, `audio_mel.py`, `streaming_engine.py`, `decode_chain.py`, `quickstart.py`, `tokenizer.json`, `LICENSE`, and `NOTICE` were inspected. The server/evals READMEs were read. I did not run the model, load weights, or reproduce any benchmark.
- The released code uses `transformers` 5.14.1 per `config.json`; the modeling code is custom (`trust_remote_code=True`). The quickstart verifies on a bundled sample and a reference JSONL fixture. There is no public training-data or annotation release in the material I read.
- The tokenizer has 14 added special tokens; the paper/model card document 11 turn/state tokens plus audio start/end. `<|audio_pad|>` is code-only. The 50-ID gap between the tokenizer's 252,238 entries and the config's 252,288 vocab is undocumented.

### 8.3 Open questions / what would change the assessment

1. **Annotation criteria for "contentless" and "semantically complete."** Without them, the taxonomy's boundaries are not reproducible. A released annotation guideline or dataset would materially change how much of the vocabulary can be borrowed.
2. **Per-class confusion and reaction false positives.** The paper reports event F1, not a confusion matrix or a false-trigger rate for laughter/reactions. A confusion matrix would show whether backchannel is confused with turn taken, third party, or silence.
3. **Training data and class balance.** The paper says dual-channel conversational data but does not publish sources/size. Class balance affects the optimal thresholds and the backchannel/resumed weakness.
4. **Consumer-GPU latency and co-location.** The 7.5/53.3 ms numbers are H200/internal-engine. A measured profile on a single consumer GPU with co-located chat/TTS would determine whether the 320 ms budget holds; the server README's warning is a direct caution.
5. **Quantization fidelity.** The community GGUF/MLX/INT4 derivatives are untested. If a tiny model were deployed locally, quantization quality and decode-chain compatibility would need measurement.
6. **Hosted vs open mismatch.** The hosted API uses a 160 ms turn detector and its own TTS; the open release is 320 ms. Any claim about "Fish's realtime turn detection" must specify which.
7. **License boundary for our use.** Internal use in our own product may fall under the community commercial license if below $500k revenue; hosted/API use requires a separate license. This is a legal/operational question, not a research finding; get review.
8. **The 50-ID vocab gap and `audio_pad`.** If replicating the tokenizer/model, verify the embedding rows and the exact 8-token row. The code is the authority; the paper Eq. 1 omits `audio_pad`.

---

## 9. What is worth borrowing for a cascade with a tiny decision model

This section is the design takeaway, not an adoption recommendation. The goal is to extract vocabulary, semantics, and mechanics that improve our decision-question design for a tiny audio-decision model (Jev-Tiny class, task cls, ~1 GiB Q8, rolling windows), not to move to a 4.86B model.

### 9.1 Vocabulary design: separate the axes, don't collapse them

Fish's most transferable idea is that turn-taking is not one question. Its eight tokens are a small factorial:

- **Who is speaking?** user silent / user speaking / third party.
- **What is the user's speech doing?** turn taken / backchannel / eager end / resumed / end.
- **What is the assistant doing?** playing / idle (input state).

For our cascade, the two current questions collapse different axes:

- "Is anyone speaking in this audio?" mixes voice activity, speaker attribution (user vs background), and (implicitly) turn relevance. Our Spike C result is the proof: plain presence scored 0.806 balanced accuracy, and a presence-only trigger fired on 9/9 reaction takes because reactions and interruptions are both "user making sounds while Bella talks."
- "Has the speaker finished their current conversational turn?" mixes acoustic end, semantic completeness, and commit safety. Our 0.4 s candidate + 5 s force ceiling is a policy layered on top; the model's probability is being asked to carry all three.

Borrow the vocabulary discipline, not the exact 8 labels. A tiny model can use a small set of **explicit, mutually exclusive per-window classes** plus a deterministic policy. A workable schema for our two stages:

**Stage 1 (barge-in, while assistant playing):**
- `USER_CONTENT_TURN` — user speech with semantic content that is trying to take/continue the turn.
- `USER_REACTION` — brief contentless user vocalization (acknowledgment, filler, laugh, aside) while the assistant plays.
- `NONUSER_SOUND` — third-party/background speech or sound while the user is silent (or, if your mic can't attribute, "not attributable to the user").
- `USER_SILENT`.
- Optionally `USER_SPEAKING_UNATTRIBUTED` if you cannot isolate the user channel; treat it as ambiguous/hold rather than interrupt.

**Stage 2 (EOU, assistant idle):**
- `USER_SPEAKING_CONTENT` — user speech with semantic content; can be a continuation or a complete turn.
- `USER_BACKCHANNEL` — contentless user vocalization (usually not a turn; while idle, Fish maps it to turn taken, so your policy must decide whether a contentless "mm-hm" ends the turn or is just a reaction).
- `USER_SILENT` / `NONUSER_SOUND` as above.
- The model does not need separate `eager`/`resumed`/`end` labels if your policy has a confirmation window and a resumed detector; but if you can afford three outputs, they are useful (see §9.2).

If a single binary is unavoidable, at minimum:

- ask the barge-in question **only while playing**, and phrase it as intent/content, not presence: "Is the user speaking with content that tries to take the turn?" rather than "Is anyone speaking?".
- add a **reaction** question or a third output: "Is the user making a non-interrupting reaction?" Use it to suppress the interrupt trigger; do not treat reaction as silence.
- condition on the assistant state explicitly. Fish's `<|asst_playing|>`/`<|asst_idle|>` are separate input tokens; the same audio means different things in each state. Your cascade knows the state; pass it as a feature, a separate prompt, or a state-conditioned question. This is cheap and likely more valuable than a bigger model.
- include a "no transition/background" option. Fish's background tokens are not abstention, but they prevent the model from forcing an event every window. If your classifier is forced binary, use thresholds/consecutive windows and a "none" fallback rather than pretending every window is an event.

Do not ask the tiny model to decide "commit" and "complete" in one probability. Fish separates eager (tentative) from end (commit) and adds resumed. If your tiny model can only output one score, make it the **eager/complete** score and put the commit logic (confirmation window, silence timeout, resumed check) in deterministic policy. That is exactly what Fish's state machine does, and it lets you tune the model and the policy independently.

### 9.2 Token semantics: tentative vs committed; reaction vs interrupt

The most transferable semantic distinction is **tentative vs committed**:

- **Eager/tentative end**: the user paused after a semantically complete utterance; the agent may draft/plan but should not necessarily commit or play. It is revocable.
- **End/commit**: the turn is committed after a confirmation window or silence timeout; the agent plays/commits.
- **Resumed**: the user speaks again before the commit window closes; discard the draft, reopen, roll back.

This maps onto a practical two-stage EOU policy:

1. Candidate at a short silence delay (our 0.4 s).
2. Tentative end / "hold" at a slightly longer delay (Fish's confirmation is 2+1 chunks ≈ 0.96 s; the server's `derived` trigger is 1 s). During this window, keep listening, keep the reply draft unplayed, and watch for resumed speech.
3. Commit if silence holds; discard/roll back if the user resumes; force-commit at a max-wait ceiling (our 5 s) so a broken decision model cannot hang.

Our current Jev EOU already behaves like a tentative detector: it holds through 3.3 s pauses and force-commits at 5 s. The Fish vocabulary suggests making the **tentative** state explicit in the policy and telemetry (`candidate` -> `tentative` -> `commit`/`resumed`), rather than treating the first high probability as commit. That would let you:

- log whether a decision was eager vs commit vs resumed;
- tune the confirmation window separately from the model threshold;
- roll back a speculative draft (if you add one) without pretending the model never saw the turn end;
- avoid coupling resumed detection to the same probability that fired eager. Fish's state machine couples them and loses resumed F1 (85.9 -> 80.3); a separate resumed check during the tentative window can avoid that coupling, at the cost of another decision or a deterministic "any speech in the window" rule.

For reaction vs interrupt, the semantics are:

- **Backchannel/reaction**: brief, contentless, non-turn-taking user vocalization while the assistant plays. Action: ignore/continue; do not stop playback.
- **Turn taken/interruption**: user speech with semantic content, under any state; or contentless while idle. Action: stop playback, cancel draft, open the user segment.
- The distinction is **contentful vs contentless** and **state-dependent**. It is not "any overlap" or "any voice." Our 2/9 reaction false-fires with the turn-seeking question show the boundary is not trivial; a dedicated reaction class and a higher/consecutive requirement are the obvious mitigations.

Fish's staging is also worth copying: the model often emits `user speaking` for the opening 1-2 chunks before `turn taken`; the bridge starts the user segment from the first `user speaking` chunk to avoid clipping. For our barge-in, this suggests:

- start capture/routing at the first voice onset or first `user speaking`-like evidence;
- delay the hard stop (TTS stop, epoch bump) until intent evidence accumulates (e.g. 3 consecutive windows above threshold);
- if the intent evidence never accumulates, treat it as a reaction/background and continue;
- exclude third-party/background chunks from the interrupting segment.

This gives you a two-stage barge-in: activity (low cost, start capture) and intent (higher cost, stop playback). It also reduces clipping of the user's first words, which is a transcript-fidelity issue in our spec.

### 9.3 Decision emission and mechanics worth copying

- **Per-window classification, not per-token generation.** If your tiny model emits one label/probability per audio window, you are already in Fish's shape. Define window length, hop, and decision latency explicitly. Fish uses 320 ms windows with a 15 ms mel overhang; the exact number is less important than making the window/hop/decision-delay contract explicit. A 200-400 ms window is a reasonable starting range; shorter windows reduce quantization latency but increase compute/variance and may miss short reactions; longer windows improve robustness but add delay. Tune on your cost matrix.
- **Two-chunk smoothing + cooldown + voice re-arm.** Copy the pattern: `score(e) = p_{k-1}(e) + p_k(e)`; threshold; cooldown of 2 windows; re-arm the eager event after a voice event. This reduces duplicate/flicker events and improves precision at the cost of up to one window of latency. Fish's defaults are theta 0.6, theta_ev 0.2, tol 2, voice_rearm eager [CFG; CODE]. Do not copy the numbers blindly; tune them on your data, but copy the structure. The key is to make the model's per-window probabilities stable before converting them to events.
- **State machine around the model.** Do not expose raw labels; map them through a small grammar with states (idle / turn active / tentative / draft pending) and valid transitions. This fixes impossible sequences (end without start, resumed outside the tentative window, orphan events) and gives you a place for timeouts and force commits. Fish's state machine is about 200 lines; a smaller version for two stages is feasible. The state machine should own the commit action, not the model.
- **Explicit assistant-state input and bridge.** Pass whether the assistant is playing/idle (and, if you implement speculative drafting, whether a draft is pending) to the model or policy. Fish's bridge uses the model events plus its own state to stop/start/discard/play. Your loop already knows these states; make them explicit inputs rather than implicit context. This is especially important if the same model/question is used in both idle and playing modes.
- **Preroll and reset.** Fish uses a 4-chunk (1.28 s) silent preroll to avoid cold-start artifacts; soft reset at 906 chunks (~290 s) at a quiet pause and hard reset at 2,000 chunks (~10.7 min), carrying the latest background token. If your tiny model is stateless per window, a preroll is less critical, but a context/session reset may still prevent drift if it has recurrent state or a long prompt/context. Copy the pattern (soft reset at a quiet boundary, hard cap, carry a background prefix), not the exact chunk counts; they are tied to 320 ms chunks and a 2,000-chunk cap.
- **Decode chain as the deployment contract.** The model's raw output is not the agent action. Build a small decoder that: (a) aggregates/smooths, (b) enforces a grammar, (c) applies timeouts/force commits, (d) maps to actions, and (e) logs the rule/trigger. Fish's `rule` strings and server `trigger` fields (`model`/`derived`/`timeout`) are a good telemetry pattern. For our PH3/PH4 traces, this means recording whether a commit was `eou`, `eou-force`, `timer`, or `derived`, and whether an interrupt was `intent` or `recovered`/`reaction`.
- **Latency budget and watchdog.** Budget per-window compute and queueing, not just model latency. The production engine's 7.5 ms p50 is H200/internal; the reference is 55.3 ms; the server warns that a busy LM can push chunks past 320 ms. On a single consumer GPU with co-located chat/TTS, measure p95/p99 under your actual load and add a watchdog/fallback: if the decision path misses its deadline, fall back to the timer/disable barge-in for that turn rather than blocking playback. Never let the turn decision become a reason audio stops.
- **Resident state / batching / CUDA graphs (only if applicable).** Fish's serving engine keeps sessions resident, batches waiting chunks, captures CUDA graphs, and uses FP8 KV/FP32 recurrence. If your tiny model is stateless per window, most of that is unnecessary; request overhead/queueing may dominate. If your model has rolling/recurrent state, a resident per-session state and batched rounds can help. The transferable lesson is to measure the whole serving round (encode + decision + queue), not just model forward pass, and to design for the tail.

### 9.4 Concrete redesign options for our two questions

**Option A — minimal, keep one Jev call per question, add state and reaction handling.**

- Stage 1 (barge-in, while playing): keep the turn-seeking question, but:
  - window 1.0 s / hop 0.5 s (as Spike C);
  - require 3 consecutive windows above a tuned threshold (Spike C used 3, p >= 0.6; the report's grid missed consecutive 3, so re-run the sweep with it);
  - add a reaction class/question if the model supports a third output; otherwise use a deterministic reaction guard (e.g. very short/dense laughter patterns) or accept the residual 2/9 false-fires and tune the consecutive count upward for reaction safety;
  - start capture at the first voice/onset, commit the interrupt only after 3 consecutive intent windows; if intent fades, continue playback;
  - log `interrupt.detect` with the raw p, window, consecutive count, and rule (`intent`/`reaction`/`ambiguous`).
- Stage 2 (EOU, idle): keep the finished-turn question, but:
  - candidate at 0.4 s, tentative hold at ~1 s, commit at ~1 s if silence holds, force commit at 5 s;
  - add a resumed check during the tentative window (any speech / a "continuing?" question) with the same 3-consecutive logic;
  - log `candidate`, `tentative`, `commit` (`eou`/`eou-force`/`timer`), and `resumed` separately;
  - tune the confirmation window and max-wait on the cost matrix, not just balanced accuracy.

**Option B — two outputs per window (activity/attribution + illocution).**

- Head 1: user speech / non-user / silence (or user / unattributed / silence if attribution is hard).
- Head 2: contentful turn-taking / backchannel-reaction / continuation (three classes), state-conditioned.
- Combine with a state machine: interrupt on contentful turn-taking while playing, with 3 consecutive; ignore backchannel/reaction; on continuation during a tentative EOU, cancel/roll back; on non-user/silent, advance timers.
- This is closer to Fish's 8-way design and gives stage 3 a vocabulary, but it may be harder to prompt/validate with a tiny cls model. If Jev-Tiny is text-prompted binary, this may require a separate model or a multi-label setup; treat it as a design target, not a guaranteed drop-in.

**Option C — three-way per window with state, collapsed from Fish's 8.**

- Labels: `USER_CONTENT_TURN`, `USER_BACKCHANNEL_REACTION`, `USER_CONTINUATION`, `NONUSER_SOUND`, `SILENT`.
- Policy: interrupt on `USER_CONTENT_TURN` while playing, 3 consecutive; ignore `USER_BACKCHANNEL_REACTION`; on `USER_CONTINUATION` during tentative EOU, discard/roll back; on `NONUSER_SOUND`, no turn change; on `SILENT`, advance timers; on ambiguity, hold/continue rather than stop.
- This is the most direct mapping to Fish's semantics and the best vocabulary for a future stage-3 backchannel feature. It requires a model that can output 5 classes, or a combination of questions; if the tiny model is binary, use two binaries (is it user speech? is it contentful/turn-taking?) plus state.

**Question wording.** Fish's token names suggest phrasing that names the action and the state, not just presence. Examples to test (the wording is a free variable; our current question text is also a free variable per Spike C):

- Barge-in: "Is the user speaking with content that tries to take the turn?" (current intent question) vs "Is the user making a non-interrupting reaction?" vs "Is the user's speech contentful enough to interrupt?"
- EOU: "Has the speaker finished their current conversational turn?" (current eager-style) vs "Is the speaker's turn complete and unlikely to continue?" (commit-style) vs "Is the speaker still likely to continue?" (resumed-style).
- If you can ask only one EOU question, keep the current "finished?" wording and make the commit policy explicit; do not change the wording to "safe to reply" unless you also want the model to judge reply-worthy, which is a different question (Fish explicitly leaves "whether the utterance warrants a reply" to the downstream reply model [P §2.4]).
- If you add a reaction question, phrase it as non-interrupting: "Is the user making a non-interrupting reaction (acknowledgment, filler, laugh, aside) while the assistant speaks?" This is closer to Fish's backchannel definition than "Is anyone speaking?".

### 9.5 Evaluation and cost weighting

- **Event-level, not chunk-level.** Fish explicitly avoids chunk accuracy because most chunks are background; use event-level P/R/F1 with tolerance windows. Define tolerances per event in your domain (e.g. turn start ±320 ms, eager end ±640 ms, commit ±1 s), and count duplicates/orphans as false positives. Fish's windows are [-1,+6] chunks for turn/backchannel/EOT and [-1,+2] for eager/resumed; adapt to your hop/window [P §5.1].
- **Separate raw from deployed.** Report model raw argmax and the full decode chain separately. Our PH3/PH4 traces should similarly distinguish the model decision from the policy commit (`eou` vs `eou-force` vs `timer`; `intent` vs `reaction` vs `ambiguous`).
- **Cost-weighted decisions.** Our costs are asymmetric: a false interrupt kills the story; a missed interrupt is usually benign (the user repeats); a premature EOU cut is high; a delayed reply is medium. Spike C already found that presence accuracy is the wrong bar; the intent/reaction separation is the right target. Tune thresholds/consecutive counts to the cost matrix, and report the full curve (false-interrupt rate vs interrupt latency vs repeat rate), not a single balanced accuracy.
- **Open-loop vs closed-loop.** Fish evaluates open-loop replay (recorded assistant state) and closed-loop (system's own decisions) separately. Our EOU and barge-in evaluations should also separate: model accuracy on fixed windows vs end-to-end behavior with the loop, fallbacks, and TTS stop. A model that looks good open-loop can still cause premature cuts or false interrupts in closed loop.
- **Stress conditions.** Test overlap, background talkers, music/noise, telephone/reverb/dropouts, and reactions of different types (laugh, sympathy, aside, filler). Fish's background table shows missed turn ends rising under competing speech/music; our corpus has reaction and playback-silent controls, which is a good start. Add a "third-party/background talker" class if your mic can pick one up; otherwise a presence-only trigger will false-fire.
- **Inter-rater/definition check.** Before trusting a reaction-vs-interrupt label, define "contentful" and "non-interrupting" in the annotation guide. Fish's public paper does not; our corpus manifest should. Otherwise the model's learned boundary and your eval boundary may not match.

### 9.6 What not to copy / cautions

- **Do not copy the 4.86B architecture or require an 8-token vocabulary.** A tiny model can use a 4-5 class schema plus a state machine. The transferable parts are the label semantics, the assistant-state conditioning, the tentative/commit split, the two-stage smoothing, and the decode chain — not the parameter count or the hybrid backbone.
- **Do not assume "contentless" is lexical/ASR-based.** The model is audio-only plus a binary state; it has no transcript and no published annotation guideline. If your decision depends on lexical content (e.g. did they finish the sentence?), an audio-only tiny model may not be the right tool; a small ASR/LLM or a hybrid may be needed. Fish's own cascade adds a separate semantic pause verifier, which suggests ATD alone is not sufficient for semantic completeness in their design.
- **Do not assume backchannel = all non-interrupting reactions.** Fish's backchannel includes laughter and fillers; it does not document separate sympathy/amusement/aside classes. If stage 3 needs to generate or distinguish reactions, you need a finer taxonomy or a separate model.
- **Do not assume the third-party token solves overlapping speech or background talkers while the user is speaking.** It is defined for non-user sound while the user is silent; the robustness table shows missed turn ends under competing speech/music. If your mic is a single channel with bleed, third-party classification may be insufficient; speaker attribution or beamforming may be needed.
- **Do not assume the 320 ms open release matches the hosted service.** The hosted API uses a 160 ms turn detector and its own TTS; the open-weight eval package uses S2-Pro, while the paper's cascade uses Drama 3. The numbers are not a single consistent system [EVAL]. If you compare to vendor claims, specify chunk size, TTS, serving stack, and hardware.
- **Do not assume the license allows hosted/API use.** FACL v1.1 explicitly includes turn detection in the definition of Hosted Service and requires a separate written license for hosted services, regardless of revenue. Internal use in your own product may fall under the community commercial license if below $500k revenue, but get legal review. The license also restricts using ATD outputs to train a different turn-detection/understanding model (excluding derivatives), which matters if you were considering distillation/fine-tuning.
- **Do not assume the published latency transfers.** H200/B200, internal engine, precomputed log-mel, batched rounds/CUDA graphs, reference 55.3 ms. Our RTX 4070 Ti SUPER and co-located chat/TTS are different. The server README's warning about a busy language model is a direct caution; measure p95/p99 under load and add a watchdog/fallback.
- **Do not treat the community quantizations as validated.** They are unofficial and untested here; check fidelity, tokenizer/config compatibility, and license before using them.

### 9.7 Bottom line

Fish's ATD is a useful **vocabulary and state-machine reference** even though it is a 4.86B model we are not adopting. The transferable design is:

1. Model per-window **user state** (silent/speaking/third-party) and **illocution** (turn-taking/backchannel/eager/resumed/end) separately, conditioned on **assistant state**.
2. Make the decision **tentative vs committed**: eager/complete -> draft/hold -> confirm -> commit, with `resumed` only inside the tentative window and a deterministic force ceiling.
3. Treat **reaction/backchannel** as its own class/action (ignore/continue), not as silence and not as an interrupt; use a two-stage barge-in (activity starts capture, intent stops playback) to avoid clipping and false stops.
4. Put the **decode chain** around the model: two-window smoothing, cooldown, grammar, timeouts, rule/trigger logging. The model scores; the policy owns commit.
5. Evaluate **event-level, cost-weighted**, with raw vs deployed and open-loop vs closed-loop separated; optimize false-interrupt/reaction safety, not just VAD accuracy.

For our stack specifically: the plain "Is anyone speaking?" trigger is the wrong instrument for barge-in (Spike C: 0.806 balanced accuracy, 9/9 reaction false-fires). The turn-seeking question is better, but the Fish vocabulary suggests adding an explicit reaction/backchannel class and making the tentative/commit logic explicit. That could reduce the 2/9 reaction false-fires and the 29% repeat/missed-interrupt cost, at the price of some interrupt latency; the right trade-off should be measured with the cost matrix, not assumed. The Fish model also shows that a small decision model can be wrapped in a grammar/policy that is more reliable than its raw probabilities, which is likely more valuable for our tiny Jev-Tiny than any particular token ID.

---

*Prepared 2026-12-17 as a read-only research survey. No project files were modified; no weights were loaded or inference run; nothing was saved to the vault/knowledge base. The survey file is the deliverable.*
