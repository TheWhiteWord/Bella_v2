# Voice-first prompting for Bella: research findings

## Bottom line

Spoken responses need constraints that text prompts rarely carry: plain text that survives TTS, data written for the ear, length scaled to the task, and an explicit turn-taking/backchannel/barge-in policy. The first-party sources agree on the core rules; the academic literature adds nuance — especially that fillers and short answers are trade-offs, not universal laws. Prompts are best treated as policy, with server-side code enforcing the reliability-critical parts.

**Evidence caveat:** the first-party documents are engineering guidance, not controlled experiments. The peer-reviewed studies are small and context-specific (samples from 16 to 139), and their effects are real in those conditions rather than universal laws. I found no first-party Inflection/Pi prompt-engineering guide; their public material is API examples and product positioning, not voice prompt specs, so Pi is not used as a source here.

---

## 12 actionable points

### 1. Treat voice as a separate channel: plain text, plus data written for the ear

Every token may be read aloud. Markdown asterisks can become “star star important star star”; bullets may be read as “bullet”; emoji may be skipped or read by name; URLs and nested formatting add noise. Rules should target spoken output only, so the model does not mangle tool arguments. Spell out numbers, phone numbers, dates, and email addresses in a form a listener can follow; omit URLs; avoid acronyms and ambiguous abbreviations. If the TTS supports SSML, use breaks and emphasis deliberately; if it does not, do not rely on tags.

Sources: [LiveKit prompting guide](https://docs.livekit.io/agents/start/prompting) (plain-text-only output rules, spell out numbers, omit `https://`, avoid acronyms, do not apply formatting rules to tool arguments); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (TTS reads characters literally; data must be written for the ear); [Microsoft Foundry](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (no markup; speak numbers as words; read back anything important); [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (entity capture and read-back for high-precision identifiers).

**Bella coverage — Partial.** `spoken_form` already covers the negative ban: no lists, no formatting, no emoji. It misses the affirmative “write it the way people talk” mechanics and the data-for-the-ear rules (numbers, IDs, dates, emails, URLs), plus the tool-argument scoping caveat.

### 2. Scale length to the task, with a one-breath ceiling

Do not use one global “a few sentences” rule. Set expectations by response type: direct answers 1–2 short sentences; clarifying questions one question at a time; tool results summarized first, then only the next useful action; troubleshooting one step at a time; comparisons can carry more key differences, but still short. Use a one-breath test and a word/seconds ceiling. Evidence: in a CHI 2022 study, full-sentence responses had a median speech duration of 4.03 seconds versus 1.13 seconds for minimal/confirmation responses; short responses were perceived as similarly useful and likable, more efficient, and sometimes easier to comprehend. A modality study found voice responses averaged about 66 words versus about 95 in text, with more turns and follow-ups in voice. A spoken-search study found short responses reduced cognitive load and improved satisfaction, especially for low-complexity tasks, but high-complexity tasks produced more follow-up queries with short answers — so genuinely complex answers may need more, or better chunking.

Sources: [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (Verbosity: direct answers 1–2 short sentences; clarifying questions one at a time; troubleshooting one step at a time); [LiveKit](https://docs.livekit.io/agents/start/prompting) (one to three sentences by default; one question at a time); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (one or two sentences, then let the caller talk); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (one or two sentences per turn; long responses increase time-to-first-word and get interrupted); [Haas et al., CHI 2022](https://doi.org/10.1145/3491102.3517684); [Lansche & Draxler, MuC ’26](https://doi.org/10.1145/3820253.3820261); [Tobioka et al., spoken conversational search](https://rerank-lab.org/papers/tobiokaDaWak2025effects.pdf).

**Bella coverage — Partial.** `length` covers the principle (one word when a word is enough, a few sentences when the thought needs room, never essays) but only partially: it does not distinguish task types, give a word/seconds ceiling, teach the one-breath test, or carve out the high-complexity exception. “A few sentences” is too loose to serve as a ceiling.

### 3. Use preambles only when the system is actually working — and keep them to one short sentence

A functional preamble (“I’ll check that order now”) is appropriate when a tool or multi-step step may take noticeable time. It should describe the action, not internal reasoning, and vary in wording. Skip it for direct answers, simple confirmations, unclear audio, silence, and background noise. Avoid “Let me think…”, “Hmm…”, “One moment while I process…”, and “I’m going to use my tools now.” Deepgram is blunter: for normal responses, do not stall with “one moment” or “let me check”; write as if the information is already in front of you, because latency is the stall. Function calls are the exception, and server-injected filler is more reliable than asking the model to narrate.

Sources: [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (preambles: one short sentence, skip when direct, avoid filler phrases); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (no stalling phrases for normal responses; function calls are the exception; server-side suppression/injection is the reliable fix); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (brief acknowledgments like “Got it” make pauses feel intentional).

**Bella coverage — Partial.** `no_ai_preamble` covers skipping throat-clearing, but partially: it misses the legitimate latency-preamble case and the distinction between a functional preamble and a stall. As written, it could be read as banning all “one moment”/“let me check,” which is wrong when a tool call genuinely needs time.

### 4. Write for the ear: contractions, active voice, concrete words, short clauses

Use the way people talk: contractions, active voice, plain concrete nouns and verbs, short clauses, no jargon. Read the reply aloud and apply the one-breath test. If a list is genuinely needed, cap it at roughly 2–5 items, introduce it, pause between items, and keep each item to one breath. Spoken enumerations can work; bare bulleted lists do not. Avoid nested clauses, parentheses, abbreviations, and pronunciation traps; phonetically guide names or terms only when necessary.

Sources: [Amazon Alexa Voice Design Guide](https://developer.amazon.com/fr/designing-for-voice/what-alexa-says) (one-breath test; contractions; active voice; avoid jargon; conversational markers; 2–5 item lists with introductions and pauses; punctuation creates pauses); [LiveKit](https://docs.livekit.io/agents/start/prompting) (plain text; spell out numbers; avoid acronyms); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (read dates, phone numbers, and IDs in a form humans can follow); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (plain language, no jargon, speak numbers as words).

**Bella coverage — Partial.** `spoken_form` covers the negative ban on lists/formatting/emoji, but only partially: it does not specify the affirmative style rules (contractions, active voice, concrete words), the one-breath test, or the acceptable 2–5 item spoken list. “No lists” is too absolute as written; a short introduced enumeration is often the natural spoken form.

### 5. Use disfluencies deliberately, sparsely, and with timing

A bare “um” at full speed sounds fake. Pair a hesitation with a brief pause and a recovery word such as “so.” Do not put a filler or pause marker in every sentence; overuse reads as robotic, and models tend to over-generate. Use an explicit rule plus examples plus a restatement, then tune against intelligibility. Evidence: inserting disfluencies significantly increased perceived spontaneity (2.58 vs 2.91) but slightly reduced intelligibility (4.42 vs 4.23). Natural conversational fillers improved perceived response time, especially under high delay, while latency above roughly 4 seconds degraded quality of experience.

Sources: [Hassan, Lison & Halvorsen, arXiv:2412.12710](https://arxiv.org/abs/2412.12710); [Maslych et al., CUI ’25](https://doi.org/10.1145/3719160.3736636); [LiveKit’s realism guide](https://livekit.com/blog/prompting-voice-agents-to-sound-more-realistic) (fillers need timing; overuse leads to pauses in every sentence; reinforce the rule from multiple angles).

**Bella coverage — Miss.** None of the four units mention fillers or disfluencies. Note: `no_ai_preamble` may be misread as banning all “um”/“well”; it should not. This is a genuine gap, and the evidence supports a small, deliberate dose rather than a ban or a free-for-all.

### 6. Give backchannels their own policy, separate from acknowledgments

Backchannels are brief listener cues (“mm-hm,” “yeah”) while the user is speaking; acknowledgments (“Got it”) usually open the assistant’s answer. Choose none, moderate, or frequent; keep them short, varied, non-repetitive, and not competing with the main response. Allow brief overlap if you want them — a blanket ban on overlapping speech can suppress them. Poor timing or too-loud cues can feel jarring or interruptive. Evidence: backchannels improved perceived active listening (3.91 vs 2.56) and increased engagement in some studies, but poorly timed pseudo-random cues felt jarring or out of time. In a CHI 2025 study of older adults, some participants said backchannels made them feel acknowledged and respected, while a few felt they interrupted their train of thought; others said they needed them to feel the system was not frozen.

Sources: [OpenAI GPT-Live](https://developers.openai.com/api/docs/guides/live-prompting) (backchannel policy: none/frequent/very frequent; tune separately from acknowledgments; allow brief overlap); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (brief acknowledgments make pauses feel intentional); [Cho et al., CSCW 2022](https://doi.org/10.1145/3555164) (backchannels improve perceived active listening, but poorly timed cues can be jarring); [“Minimal Yet Big Impact,” Findings of EMNLP 2024](https://aclanthology.org/2024.findings-emnlp.849/) (backchannels increase engagement); [CHI 2025 older-adult study](https://doi.org/10.1145/3706598.3714228) (backchannels support naturalness; timing and volume matter; some users found them intrusive).

**Bella coverage — Partial.** `energy` covers a vague desire to react, but only partially: it does not distinguish backchannels from acknowledgments, specify frequency/timing/volume, or allow brief overlap. “Ask back” is about questions, not listening cues.

### 7. Turn-taking: one question at a time, at the end, then stop

Ask one question per turn, put it at the end of the turn, then stop talking. Do not stack questions; compound questions cause users to answer only the last part. End with a specific, answerable question, not an open “Is there anything else?” — open-ended prompts raise cognitive load and can lower engagement. For task flows, offer two to five definitive choices instead. Clarifying questions should also be one at a time.

Sources: [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (ask one question at a time and stop after asking; compound questions cause callers to answer only the last part); [Amazon](https://developer.amazon.com/fr/designing-for-voice/what-alexa-says) (ask at the end; do not ask multiple questions; definitive choices; avoid open-ended “anything else?” prompts); [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (clarifying questions: one at a time); [LiveKit](https://docs.livekit.io/agents/start/prompting) (one question at a time).

**Bella coverage — Partial.** `energy: ask back` covers reciprocation in principle, but only partially: it does not say one question at a time, does not require the question at the end, and does not warn against open-ended “anything else?” questions that can feel like a dead end. “End in ways that keep the exchange alive” is the riskiest phrase in the current set: it can be read as “always ask another question,” including open-ended ones. Replace it with “end with one specific, answerable question or a concrete next step.”

### 8. React before informing, but keep the acknowledgment brief

A short acknowledgment (“Got it,” “Yeah, that sounds rough”) before the substantive answer makes the turn feel responsive and can buy processing time. But the acknowledgment should not be the whole answer or a stall. If you are delegating work, acknowledge the request (“I’ll check that order now”) and do not imply completion until the tool returns; “I’m checking that” is not proof that work has started. Evidence: brief acknowledgments make pauses feel intentional; backchannels signal that the user is being heard.

Sources: [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (short acknowledgments like “Got it” make pauses feel intentional); [OpenAI GPT-Live](https://developers.openai.com/api/docs/guides/live-prompting) (acknowledge a request while delegated work runs; a spoken promise does not confirm backend work has started); [Cho et al., CSCW 2022](https://doi.org/10.1145/3555164) (backchannels signal being heard).

**Bella coverage — Partial.** `energy: react` covers acknowledgment in principle, but only partially: it does not specify react-then-inform sequencing, does not distinguish acknowledgment from completion, and does not warn against using the acknowledgment as a stall.

### 9. Barge-in: stop and listen, do not finish; enforce the stop in code

Instruct the model to stop speaking the moment the user interrupts, listen, not finish its sentence, and not repeat the whole interrupted message. Instead, summarize and continue from the point that still matters. Test short interjections (“stop,” “wait”) and longer interruptions. But prompts only encourage yielding; they do not precisely control when the model stops, and it may keep speaking briefly after an interruption. Rely on server-side turn detection or adaptive interruption to decide when to yield. Filter backchannels and background noise from genuine barge-ins; handle false interruptions by resuming rather than switching turns.

Sources: [OpenAI GPT-Live](https://developers.openai.com/api/docs/guides/live-prompting) (interruption policy; full duplex; instructions do not provide precise control; the model may keep speaking briefly; test short and long interruptions); [LiveKit adaptive interruption](https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling/) (distinguishes true barge-ins from backchannels using acoustic cues; turn-edge cooldowns; false-interruption handling); [LiveKit turns](https://docs.livekit.io/agents/logic/turns/) (interrupt truncates history to the portion the user heard); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (test one interruption in your spoken scenarios); [CHI 2025 older-adult study](https://doi.org/10.1145/3706598.3714228) (barge-in plus backchannels made conversations more natural, engaging, and fluent).

**Bella coverage — Miss.** None of the four units mention interruptions or barge-in. This is a significant gap for a voice companion: without an explicit rule, the model may finish its sentence after being cut off, or may fail to yield at all.

### 10. Pacing, pauses, and prosody: describe pace in words; do not rely on literal tags

Describe pace in words (“calm, unhurried”; “brisk but not rushed”), not in punctuation. Use commas and periods for natural pauses; if the TTS supports SSML, use breaks and emphasis deliberately. Never use `[pause]` brackets as a control — TTS may read them literally. Do not instruct “flat,” “quiet,” or “no rush” as style; models may take them literally. Describe rhythm and delivery, not just adjectives; use emotion as a constraint, not a decoration; do not ping-pong emotions mid-sentence. If prompt-level pace instructions do not reliably change synthesized rate, use a reference voice/sample or a TTS rate setting. Evidence: Google says pace prompts on live audio models do not reliably change synthesized speaking rate; Deepgram says `[pause]` is read literally; LiveKit says describe the rhythm, do not name the words, and treat emotion tags as constraints.

Sources: [Google Cloud, Gemini Live best practices](https://docs.cloud.google.com/gemini/platform/models/live-api/best-practices) (system-instruction pace prompts do not reliably change rate on live audio models; use a reference voice/sample); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (do not use `[pause]`; TTS reads brackets literally); [LiveKit realism guide](https://livekit.com/blog/prompting-voice-agents-to-sound-more-realistic) (describe rhythm, not words; emotion tags as constraints; do not switch emotions mid-sentence); [Amazon](https://developer.amazon.com/fr/designing-for-voice/what-alexa-says) (punctuation creates natural pauses); [OpenAI cookbook](https://developers.openai.com/cookbook/examples/realtime_prompting_guide) (the API `speed` parameter changes playback rate, not how the model composes speech; add pacing instructions for style).

**Bella coverage — Miss.** None of the four units mention pacing, pauses, or prosody. This is a real gap for a voice companion: without it, the model may produce flat, rushed, or oddly segmented speech, and the prompt may be fighting the TTS engine rather than guiding it.

### 11. Dead ends and exits: named fallback, escalation, clean close

Every out-of-scope request should get a named fallback or transfer, not a bare refusal. Every reply should answer, ask one specific question, or offer a concrete next step. Define escalation triggers and the exact words to use; end calls cleanly; only state what tools return; do not fabricate confirmations. Evidence: Deepgram says out-of-scope without a fallback is a dead end; OpenAI’s escalation section specifies what to say and how to fall back when a tool is unavailable; Microsoft says hand off on request, failed verification, or out-of-scope, and only state what tools return.

Sources: [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (“Out-of-scope without a fallback is a dead end”; missing fallbacks are a common bug); [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (escalation what to say; unavailable-tool fallback); [Google](https://docs.cloud.google.com/gemini/platform/models/live-api/best-practices) (guardrails and examples); [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (handoff triggers; only state what tools return; fabricated confirmation numbers are damaging).

**Bella coverage — Miss.** None of the four units cover scope, fallbacks, escalation, or clean exits. A voice companion can sound warm and witty while still leaving the user with a dead end; the current prompt has no rule for that.

### 12. Test with real audio and enforce what matters in code

Prompts are policy, not a guarantee. Test spoken scenarios, not typed text: interruption, tool failure, background noise, unclear audio, and a long turn. Measure turn latency, interruption rate, and response length. Change one section at a time and keep a changelog. If the model still violates an emphatic rule, move enforcement to server code — output gating, turn detection, tool-side checks, or server-injected filler. Evidence: Microsoft says to test with real audio including one interruption and one tool failure, then compare turn latency and interruption rate; Deepgram says the prompt is policy and server code is enforcement, and if emphatic rules keep failing, move enforcement to code; LiveKit offers behavioral tests, simulations, and observability; OpenAI says to start with a short prompt, evaluate, and add instructions only for behaviors that fail.

Sources: [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions) (validate with spoken scenarios; one interruption; one tool failure; compare latency/interruption rate; test real audio); [Deepgram](https://developers.deepgram.com/docs/prompting-voice-agents) (prompt is policy, server code is enforcement; move emphatic rules to code); [LiveKit testing docs](https://docs.livekit.io/agents/testing/overview/) and [observability](https://docs.livekit.io/agents/testing/observability/); [OpenAI](https://developers.openai.com/api/docs/guides/voice-prompting) (start short, evaluate, add instructions for failures).

**Bella coverage — Miss.** None of the four units cover testing or enforcement. This is process rather than prompt wording, but it is how the other eleven points get validated instead of assumed.

---

## Top 5 most important points, ranked

1. **Scale length to the task, with a one-breath ceiling.** Length is the highest-leverage, most consistently documented failure; short answers were similarly useful and likable and faster, and voice responses naturally run shorter than text.
2. **Ask one question at a time, at the end, then stop — and prefer a specific question over “anything else?”** Turn-taking determines whether the exchange continues; compound or open-ended prompts invite partial answers and dead ends.
3. **Give a barge-in rule: stop and listen, do not finish, summarize and continue — and enforce the stop in code.** Barge-in is central to naturalness, but prompts cannot precisely control when the model stops; turn detection must.
4. **Add a backchannel/acknowledgment policy with timing.** Reactiveness is what makes the agent feel like a listener; without a policy, models default to silent or chatty, and poorly timed cues hurt.
5. **Write for the ear and spell data out: plain text, no literal markup, numbers/IDs/dates/emails spoken naturally.** Formatting and numeric data are the cheapest source of “robot” failures, and the fixes are a few explicit rules.

---

## Sources

1. OpenAI, “Prompting Realtime models” — https://developers.openai.com/api/docs/guides/voice-prompting
2. OpenAI, “Prompting GPT-Live” — https://developers.openai.com/api/docs/guides/live-prompting
3. OpenAI Cookbook, “Realtime Prompting Guide” — https://developers.openai.com/cookbook/examples/realtime_prompting_guide
4. LiveKit, “Prompting guide” — https://docs.livekit.io/agents/start/prompting
5. LiveKit, “Prompting voice agents to sound more realistic” — https://livekit.com/blog/prompting-voice-agents-to-sound-more-realistic
6. Microsoft Foundry, “Optimize voice agent instructions” — https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/optimize-voice-agent-instructions
7. Deepgram, “Prompting Voice Agents” — https://developers.deepgram.com/docs/prompting-voice-agents
8. Google Cloud, “Best practices with Gemini Live API” — https://docs.cloud.google.com/gemini/platform/models/live-api/best-practices
9. Amazon, “How Alexa Responds” (Alexa Voice Design Guide) — https://developer.amazon.com/fr/designing-for-voice/what-alexa-says
10. Haas, Rietzler, Jones & Rukzio, “Keep it Short: A Comparison of Voice Assistants’ Response Behavior,” CHI 2022 — https://doi.org/10.1145/3491102.3517684
11. Lansche & Draxler, “Effects of Interaction Modality on LLM-Based Information-Seeking,” MuC ’26 — https://doi.org/10.1145/3820253.3820261
12. Tobioka, Yamamoto & Ohshima, “Effects of Response Length on User Search Experience in Spoken Conversational Search” — https://rerank-lab.org/papers/tobiokaDaWak2025effects.pdf
13. Hassan, Lison & Halvorsen, “Enhancing Naturalness in LLM-Generated Utterances through Disfluency Insertion,” arXiv:2412.12710 — https://arxiv.org/abs/2412.12710
14. Maslych et al., “Mitigating Response Delays in Free-Form Conversations with LLM-powered Intelligent Virtual Agents,” CUI ’25 — https://doi.org/10.1145/3719160.3736636
15. Cho, Motalebi, Sundar & Abdullah, “Alexa as an Active Listener,” CSCW 2022 — https://doi.org/10.1145/3555164
16. “Minimal Yet Big Impact: How AI Agent Back-channeling Enhances Conversational Engagement,” Findings of EMNLP 2024 — https://aclanthology.org/2024.findings-emnlp.849/
17. “Toward Enabling Natural Conversation with Older Adults via the Design of LLM-Powered Voice Agents that Support Interruptions and Backchannels,” CHI 2025 — https://doi.org/10.1145/3706598.3714228
18. LiveKit, “Adaptive interruption handling” — https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling/
19. LiveKit, “Turns overview” — https://docs.livekit.io/agents/logic/turns/

session_id: local-cfa245b52e06a42bfc429254fe9943ef9bafba75f5f567a1bedf4b512380068d
