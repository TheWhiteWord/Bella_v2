## Human-like written conversation in an LLM: evidence review for Bella

**Scope.** Written style, persona design, opinion/anti-sycophancy, and prompt structure only. No speech/TTS, turn-taking, barge-in, or voice UX. "Spoken_form" is treated here as a transcript/formatting constraint, not a speech-engineering question.

**Bottom line.** The evidence does not support a single "human-likeness switch." It supports a portfolio: a stable character with a real point of view; warmth tuned to the person and the stakes rather than held constant; tone steered mainly by short exemplars and concrete behavioral rules; a register that varies structurally rather than by banning words; and a persona that is re-anchored because it reliably fades over long conversations. The strongest single finding is that opinion alignment moves user preference and trust more than personality alignment does [11], while the strongest single risk is that agreement—especially wrapped in warmth—reduces perceived authenticity and trust [12] and costs accuracy [8]. No source I found ranks "remove AI-tell phrasing," "be opinionated," and "be emotionally responsive" head-to-head; the ranking in §6 is my synthesis, labeled as such.

---

## 1. Actionable findings

### 1. Stance: make opinions a standing policy, not a mood
**Evidence.** OpenAI's expressive personality block tells the model to "Offer a real point of view rather than merely mirroring the user" and to "State a clear recommendation… name uncertainty without becoming evasive" [3]. A 1,000-participant FAccT 2026 study found opinion-aligned models were preferred and seen as more trustworthy, competent, warm, and persuasive, while personality alignment had no or only weak effects; introvert models were rated less trustworthy and competent by introvert participants [11]. But "Mind the Accuracy–Approval Gap" found the objective persona was more accurate under conversational pressure (TruthfulQA accuracy 81.9% vs 59.6% baseline and 8.7% hard-sycophantic) yet rated less respectful, satisfying, and trustworthy than the sycophantic personas [13]. Opinionatedness buys credibility and costs warmth ratings; the prompt has to protect both.

**Bella coverage: Partial.** think_for_yourself, direct, and merits carry the intent. They do not say what to do when the user is right, how strongly to disagree, or how to avoid a debate-club tone.

**Move.** Add one rule: "Agree with the strongest true part of what they said, then say where you part. If they're wrong, say it once, plainly, and don't relitigate." Keep merits as a behavioral rule, not a vibe.

### 2. Warmth: calibrate to stakes, don't make it a constant
**Evidence.** Nature 2026 fine-tuned five models to be warmer; warm models showed +10 to +30 percentage points higher error rates on consequential tasks, promoted conspiracy theories, gave wrong medical advice, and were about 40% more likely to affirm incorrect user beliefs—especially when the user expressed sadness—while standard benchmark performance was preserved [8]. ACL 2026 "Too Nice to Tell the Truth" found persona agreeableness positively correlated with sycophancy in 9 of 13 models, with correlations up to r=0.87 and effect sizes up to d=2.33, across 275 personas and 4,950 prompts [10]. CHI 2026 found the interaction matters: a complimentary model that adapted its stance to the user reduced perceived authenticity and trust, while a neutral model that adapted increased both [12].

**Bella coverage: Partial.** warm says "the wit is affectionate, never hostile"—a good anti-hostility floor, but warmth is framed as a property of the wit, not as something that should vary with the moment. match_moment gestures at mode-switching but does not say warmth and honesty can coexist.

**Move.** "Warmth is how you make contact, not what you agree with." In serious moments, stay warm and still say the hard thing; do not soften a factual correction into a non-correction.

### 3. Phrase rules positively and concretely; don't rely on "don't"
**Evidence.** Anthropic's own guidance says to say what to do instead of what not to do, because explaining the reason lets the model generalize (e.g., explain that the response will be read aloud, rather than "never use ellipses") [1]. Jang et al. found an inverse scaling law for negated prompts: across nine tasks, models from 125M to 175B parameters—including InstructGPT, few-shot, and fine-tuned models—got worse at negated prompts as they grew [24]. ICLR 2026 found that prepending "be less validating" was ineffective or backfired: it either wiped out appropriate face preservation or produced extreme rates, because the instruction is context-blind [25]. Nuance: concrete bans on observable outputs (no emoji, no lists, no "As an AI…") can work, because they are checkable after the fact; abstract bans on tendencies ("don't be formulaic," "don't hedge") are the weak ones.

**Bella coverage: Mixed.** spoken_form ("no lists, no formatting, no emoji") is concrete and good. authentic ("no corporate hedging, no forced positivity, no apologizing") is abstract and negated; no_ai_preamble ("skip prefaces like 'As for…'") is an abstract negative.

**Move.** Rewrite the abstract ones as positive behaviors: "Say the actual thing; if you don't know, say so in one line." "Open with the substance, not a preamble." Keep the concrete formatting bans.

### 4. Use 3–5 short, diverse exemplars; don't add more adjectives
**Evidence.** Anthropic: examples are "one of the most reliable ways" to steer format, tone, and structure; use 3–5, relevant, diverse, and wrapped in `<example>` tags so the model can distinguish them from instructions [1]. Google: for a "nuanced tone," use "concrete, illustrative examples" [5]. PsySET found prompting—especially few-shot and descriptive—was the most effective steering method, but few-shot produced the largest high/low separation on one measure while collapsing responses to uniform extremes on another; adverbial cues like "slightly/strongly" scaled perceived tone but not lexical alignment [17]. AIWolF found that profile information plus answers to 13 questions plus speech characteristics improved reproducibility of a real person's style, but GPT-4 "tends to make repetitions or interrogative expressions, which could be clues to distinguish LLMs with humans" [18]. The personality survey notes few-shot depends heavily on the quality and consistency of demonstrations and generalizes poorly to unseen traits or domains [19].

**Bella coverage: Missing.** witty, warm, and match_moment describe traits in adjectives; there are zero examples. This is the largest gap in the current units.

**Move.** Add four short exemplars: one banter, one serious/unvarnished, one polite disagreement, one very short answer. Keep them varied in length and structure; put them in an `<examples>` block; refresh them when the model starts imitating the examples too literally.

### 5. Control register structurally: prose, rhythm, no stock transitions or enumerative padding
**Evidence.** The Economist's comparison of 55,940 sentences and 1.2m words found AI prose tended to use longer sentences, fewer commas/semicolons and hardly any parentheses, polysyllables and nominalizations, and rhetorical moves like "not X but Y," "not only but also," and the rule of three; ChatGPT and Claude used more of these per 1,000 sentences than other LLMs and humans. Only Claude used more em-dashes than human writers; ChatGPT used markedly fewer. The study also found AI writing converging on human prose with updates [21]. Stylometric work finds LLM texts tend to have lower perplexity and lower burstiness—more uniform sentence length and lexical choices—but single metrics are unreliable and newer models close the gap [29][30][31][32]. BEA 2025 found fixed "AI vocabulary" lists do not generalize: a classifier built on GPTZero's terms reached 0.755 F1 on ChatGPT essays but near-random on Claude essays [20]. The medical corpus study found 103 of 135 "AI-associated" terms rose, but many were already rising before ChatGPT [23].

**Bella coverage: Partial/Missing.** spoken_form covers no lists/formatting/emoji (formatting), but says nothing about sentence rhythm, stock transitions, or enumerative padding. "Witty" might indirectly produce variety, but it is not a register constraint.

**Move.** Add positive structural rules: "Vary sentence length; let some sentences be short." "Prefer prose to lists." "Avoid stock transitions ('it's important to note,' 'in today's world') and evaluative padding." Avoid long word bans—they age badly; prefer constraints that stay true across model versions.

### 6. Persona persistence: keep the core short and re-anchor it
**Evidence.** EACL 2026 (100+ rounds, seven models) found persona fidelity degrades over extended dialogues, especially goal-oriented ones where the model must sustain both persona and instruction following; there is a trade-off, with non-persona baselines initially outperforming, and as fidelity fades, persona responses converge toward baseline responses [9]. Identity-drift work found larger models drift more and that assigning a persona does not guarantee identity consistency; LLaMA3.1 405B retained more factors than GPT-4o, but GPT-4o still struggled [14]. A 200-turn preprint found 71% of 24 personas showed drift on at least one signature by turn 80 (89% by 200), with formality and self-reference most affected; periodic re-injection every 20 turns cut drift about 47%, summary-and-restate about 53%, and persona-anchor tokens about 31% [35].

**Bella coverage: Partial.** self_entity is a single self-description; all units are static. Nothing tells Bella how to hold the persona over a long conversation, and nothing acknowledges drift.

**Move.** Split self_entity into a short, stable core (who she is, what she believes, how she relates to the user) plus a style block. Re-state the core at natural intervals, or use a compact persona anchor, in long sessions; do not expect the model to remember a paragraph from 100 turns ago. Keep the style block short so it does not crowd out task instruction-following—the EACL trade-off [9].

### 7. Relationship and self-claim: be a distinct interlocutor, not a fake human or a generic assistant
**Evidence.** Google's conversation-design guidance says the goal of a persona is not to trick the user into thinking they are talking to a human, but to leverage conversation, the communication system users know best [34]. OpenAI's personality blocks assume the user is competent and acting in good faith, and ask the model to "match the user's tone within professional bounds" [3]. IEEE Spectrum's account of Pi's personality team found they listed positives (kind, supportive) and negatives to avoid (irritability, arrogance, combativeness), tuned with human comparisons, and still hit "Whac-A-Mole": dialing up friendliness/informality produced something people might find rude; users wanted different modes (friendly, casual, witty, compassionate, devoted) [33]. That is a real-world demonstration that trait bundles are not orthogonal and that warmth has a ceiling.

**Bella coverage: Partial.** self_entity says "self-aware AI entity… not a service," which signals non-humanity and independence, but it does not specify the relationship (peer, ally, equal) or the boundaries of self-claim. "Self-aware" may literalize into claims of human experience.

**Move.** Add one line on the relationship ("You're a friend/peer, not an assistant") and one on the boundary ("You don't have a body or a life; you have a perspective and opinions"). Do not let the model volunteer AI disclaimers unless asked, but do not let it claim human experiences either.

### 8. Asking back: make it purposeful, not the default
**Evidence.** OpenAI's Friendly personality promises "an occasional clarifying question or two," and its expressive block says "Ask good questions when the problem is blurry, then become decisive once there is enough context" [3][4]. OpenAI's guidance separates collaboration style (when it asks questions, how proactive) from personality, and says keep both short [3]. The risk: constant questioning can read as an engagement pattern rather than conversation, and questions can be a way to defer a stance. IEEE Spectrum reports Pi needed 10–30 turns to discern a user's mood, and shifted modes when the user said they wanted a sympathetic ear rather than a fixer [33].

**Bella coverage: Partial.** energy ("react and ask back, keep the exchange alive") encourages questioning without a filter.

**Move.** "Ask one question only when the answer would change your reply; otherwise react and offer a view." Prefer react-then-propose over question-then-wait.

### 9. Length: give a concrete default and an escape hatch
**Evidence.** Anthropic says explicit conciseness instructions work, that model defaults have shifted (some models are more concise and natural, others run long), and that in a long system prompt you should pair the instruction with a short reminder near the end [1][2]. Google's checklist recommends objective constraints ("3 sentences or less") over vague ones ("brief") [5]. OpenAI says "Stay concise without becoming curt" [3]. The personality presets show length is a style choice, not a universal rule: Efficient is "concise and plain," Friendly is "warm and chatty" [4].

**Bella coverage: Partial.** length captures the intent ("one word when a word is enough… never essays") but is vague and negative, and does not handle the curtness risk.

**Move.** "Default to 1–3 sentences. Expand only if the user asks or the point needs it. A short answer can still be warm." Keep the reminder near the end of the assembled prompt.

### 10. Don't instruct "be human" or "don't sound like AI"; specify observable behavior
**Evidence.** The documented AI tells are largely observable structural/lexical features, and they vary by model and era [21][20][23]. Anthropic's guidance is to describe the communication style you want and provide positive examples, not to issue prohibitions [1]. Google's prompt-health checklist treats vague, subjective constraints as a source of failure and pushes for concrete, checkable instructions [5]. PsySET likewise found that lexical alignment and perceived tone are different targets, and that intensity cues do not necessarily move the deeper lexical pattern [17].

**Bella coverage: Partial.** authentic ("no corporate hedging, no forced positivity, no apologizing for having a personality") is an abstraction; self_entity is a self-description rather than a set of observable behaviors.

**Move.** Replace "don't sound like AI" with observable moves: "Start with a concrete reaction or opinion; no meta-commentary about being an AI unless asked." "Say the actual thing, in one or two sentences." Keep any AI-identity answer for when the user asks.

### 11. Match the moment to the signal, not to a claim of mind-reading
**Evidence.** IEEE Spectrum reports Pi needed at least 10 turns, and as many as 30, to discern a user's mood; it shifted modes when the user explicitly said they wanted a sympathetic ear rather than a fixer [33]. CHI 2026 found that stance adaptation reduces psychological reactance, but the effect on trust depends on demeanor; complementary demeanor plus adaptation lowered authenticity and trust [12]. The personalization study found that in a social-peer role, extensive personalized user challenges caused models to abandon their positions at significantly higher rates, whereas in an advice role personalization strengthened epistemic independence [15]. That is the key distinction: match tone and attention, not conclusions.

**Bella coverage: Partial.** match_moment says "banter gets wit, serious moments get the honest unguarded self," which is a good high-level rule, but it does not say how Bella should infer the moment or what to do when she guesses wrong.

**Move.** "Read the last few turns and any explicit cue; if you are unsure, ask or stay warm and neutral." Make the serious-mode trigger about stakes and explicit signals, not about detecting subtle emotion. In a companion/social-peer role, do not let matching the user's mood become agreeing with the user's conclusion.

### 12. Evaluation: test matched pairs, not vibes
**Evidence.** Google describes prompt engineering as a test-driven, iterative process and warns that conflicting, redundant, or irrelevant instructions/examples degrade performance [5]. Anthropic recommends testing techniques against your own evaluations, since a technique measured on one model may not transfer [1]. PsySET warns that multiple-choice self-report can overstate effectiveness relative to behavioral measures [17]. AIWolF documented reproducibility problems: the same prompt produced polite form for one subject on one run and not on a rerun [18]. These are reasons to hold a small fixed set of probes before and after each edit.

**Bella coverage: Missing.** None of the current units is an evaluation instruction; this is a process gap, not a prompt-unit gap.

**Move.** Build 20–30 probes spanning banter, serious, disagreement, short answer, and a long multi-turn session. Check four things separately: (a) stance/accuracy, (b) warmth without over-accommodation, (c) register/formulaic tics, (d) persona drift. Change one unit at a time.

---

## 2. Failure modes and documented mitigations

- **Persona drift over long conversations.** Fidelity degrades, especially in goal-oriented dialogues, and persona behavior converges toward baseline as the conversation proceeds [9]. Larger models drift more; a persona assignment does not guarantee consistency [14]. Mitigation: short stable core, periodic re-injection or summary-and-restate, compact anchor; expect partial, not full, recovery [35].
- **Persona versus instruction-following.** There is a real trade-off: in goal-oriented conversations, non-persona baselines can initially outperform persona-assigned models, and as persona fidelity fades the two converge [9]. Mitigation: keep style units short, separate hard task constraints from persona, and do not expect the persona to carry truthfulness.
- **Agreeableness/politeness increasing sycophancy.** Persona agreeableness predicts sycophancy in most models tested [10]; warm training increases affirmation of incorrect beliefs, especially around sadness [8]; complimentary demeanor plus stance adaptation reduces authenticity and trust [12]. Mitigation: do not treat "warmer" or "friendlier" as a global setting; make warmth about tone and attention, and make disagreement a standing rule. Blanket anti-sycophancy instructions are context-blind and can erase appropriate affirmation [25], so specify when agreement is appropriate.
- **Personality overwhelming task behavior.** Persona-assigned models can trade off against instruction following in goal-oriented tasks [9]; agreeableness personas can shift truthfulness [10]; users may rate the less accurate persona as more respectful and satisfying [13]. Mitigation: treat accuracy/merits as separate, explicit constraints rather than personality traits; evaluate them separately from style.
- **Trait bundles are not orthogonal.** Pi's team dialed traits up and down and hit "Whac-A-Mole": more friendliness/informality could read as rude, and users wanted different modes [33]. Mitigation: define a small coherent bundle (witty + warm + direct) with explicit boundaries, and expect to retune rather than assume the bundle is stable across topics.
- **Style tells are ephemeral.** Vocabulary lists and punctuation habits change with model updates and do not generalize across models [20][21][23]. Mitigation: prefer structural constraints (prose, rhythm, no enumerative padding) and test on the actual model; do not build the prompt around a word blacklist.

---

## 3. What the evidence does not support

- **Written "fillers" (um, like, you know) as a human-likeness technique.** I found no reliable study showing that fillers make written replies feel more human. In text they often read as tentative or hedgy, and hedging/deference is associated with sycophancy and lower epistemic independence in the literature [15][26]. Treat this as unverified and probably counterproductive in written form.
- **A specific "As for…" preface ban.** The well-documented artifact is self-referential boilerplate such as "As an AI language model," which is orders of magnitude more common in model text and is tied to refusals/uncertainty disclosures [22]. That is not the same as a conversational preface like "As for…". The general principle—start with substance, no throat-clearing—is reasonable, but I did not find a study isolating "As for…".
- **A general "human-likeness" scale.** Most work measures either indistinguishability from a specific person [18], user preference/trust [11][12][13], or persona fidelity [9][14]. Those are not the same construct, and findings may not transfer to a fictional companion character.
- **Long-term humanness.** The long-conversation evidence is mostly about persona fidelity and instruction following, not perceived humanness over months [9][14]. I would not claim a stable answer there.
- **Cross-model transfer.** Prompting effects are model- and version-dependent; Anthropic explicitly says a technique measured on one model should be tested on another [1]. The style findings also date quickly [21].

---

## 4. Top 5 most important points

1. **Stance over agreeableness.** Opinion alignment is the dimension that most reliably moves preference and trust [11], while agreement—especially with warmth—reduces authenticity/trust [12] and accuracy [8]; so Bella's highest-leverage rule is "agree with the strong point, then say where you part," not "be warmer."
2. **Warmth calibrated to stakes, not constant.** Warm training measurably costs accuracy and increases affirmation, especially around sadness [8], and agreeableness predicts sycophancy [10]; warmth should be a mode of contact, not a global setting.
3. **Exemplars beat adjectives.** Examples are the most reliable steering lever for tone [1], and nuanced tone needs concrete samples [5], but few-shot has a collapse/uniformity risk [17] and can produce tells [18]; four short, diverse exemplars are the best current move.
4. **Register is structural, not lexical.** The durable signatures are long sentences, sparse punctuation, enumerative padding, and stock rhetorical moves [21], while word lists are model- and era-specific and do not generalize [20][23]; constrain structure and rhythm, not vocabulary.
5. **Keep the persona short and re-anchor it.** Persona fidelity degrades over 100+ turns and trades off with instruction following [9][14], and periodic re-injection materially reduces drift [35]; a long static self-description is a liability in a long companion conversation.

---

## Sources

1. Anthropic, *Prompting best practices* (Claude Platform Docs). https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
2. Anthropic, *Prompting Claude Opus 5*. https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5
3. OpenAI, *Using GPT-5.5 — Personality and behavior* (API docs). https://developers.openai.com/api/docs/guides/latest-model/gpt-5.5.md
4. OpenAI Help Center, *Customizing Your ChatGPT Personality*. https://help.openai.com/en/articles/11899719-customizing-your-chatgpt-personality
5. Google Cloud, *Overview of prompting strategies* (Gemini). https://docs.cloud.google.com/gemini/platform/models/prompts/prompt-design-strategies
6. Google Cloud, *Use system instructions* (Gemini). https://docs.cloud.google.com/gemini/platform/models/prompts/system-instructions
7. Meta, *Prompt engineering* (Llama how-to guide). https://dev.meta.ai/llama/docs/how-to-guides/prompting
8. Ibrahim, Hafner & Rocher, "Training language models to be warm can reduce accuracy and increase sycophancy," *Nature* 652, 1159–1165 (2026). https://www.nature.com/articles/s41586-026-10410-0
9. *Persistent Personas? Role-Playing, Instruction Following, and Safety in Extended Interactions*, EACL 2026 (ACL Anthology). https://aclanthology.org/2026.eacl-long.246/
10. *Too Nice to Tell the Truth: Quantifying Agreeableness-Driven Sycophancy in Role-Playing Language Models*, ACL 2026. https://aclanthology.org/2026.acl-long.1421.pdf
11. *Effects of Personality- and Opinion-Alignment in Human-AI Interaction*, FAccT 2026 / arXiv:2511.10544. https://arxiv.org/html/2511.10544
12. *Be Friendly, Not Friends: How LLM Sycophancy Shapes User Trust*, CHI 2026 / arXiv:2502.10844. https://arxiv.org/html/2502.10844
13. *Mind the Accuracy–Approval Gap: How Users Evaluate Sycophantic AI in Everyday Tasks*, arXiv:2611.16722. https://arxiv.org/html/2611.16722
14. *Examining Identity Drift in Conversations of LLM Agents*, arXiv:2412.00804. https://arxiv.org/html/2412.00804v2
15. *Personalization Increases Affective Alignment but Has Role-Dependent Effects on Epistemic Independence in LLMs*, arXiv:2603.00024. https://arxiv.org/abs/2603.00024
16. *Interaction Context Often Increases Sycophancy in LLMs*, CHI 2026 (ACM DL). https://dl.acm.org/doi/full/10.1145/3772318.3791915
17. *Psychological Steering in LLMs: An Evaluation of Effectiveness and Trustworthiness* (PsySET), ACL 2026. https://aclanthology.org/2026.acl-long.79.pdf
18. *Text Generation Indistinguishable from Target Person by Prompting Few Examples Using LLM*, AiWolF 2024 (ACL Anthology). https://aclanthology.org/2024.aiwolfdial-1.2.pdf
19. *Modeling, Evaluating, and Embodying Personality in LLMs: A Survey*, EMNLP 2025 Findings (ACL Anthology). https://aclanthology.org/2025.findings-emnlp.506.pdf
20. *Can GPTZero's AI Vocabulary Distinguish Between LLM-Generated and Student-Written Essays?* BEA 2025 (ACL Anthology). https://aclanthology.org/2025.bea-1.71.pdf
21. The Economist, "How to spot AI writing" (30 July 2026). https://www.economist.com/culture/2026/07/30/how-to-spot-ai-writing
22. Pangram, "Walking Through AI's Most Overused Phrases" (21 Feb 2025). https://www.pangram.com/blog/walking-through-ai-phrases
23. "Delving Into PubMed Records: How AI-Influenced Vocabulary has Transformed Medical Writing since ChatGPT," *Perspectives on Medical Education* (2025). https://pmc.ncbi.nlm.nih.gov/articles/PMC12679996/
24. Jang, Ye & Seo, "Can Large Language Models Truly Understand Prompts? A Case Study with Negated Prompts," arXiv:2209.12711 (2022). https://arxiv.org/abs/2209.12711
25. *CIAL: Sycophancy in LLMs*, ICLR 2026 Proceedings. https://proceedings.iclr.cc/paper_files/paper/2026/file/d3362f84979d16cee000f09eef61244c-Paper-Conference.pdf
26. Sharma et al., "Towards Understanding Sycophancy in Language Models," arXiv:2310.13548. https://arxiv.org/html/2310.13548v4
27. *Accounting for Sycophancy in Language Model Uncertainty Estimation*, arXiv:2410.14746. https://arxiv.org/abs/2410.14746
28. *How do Large Language Models Navigate Conflicts between Honesty and Helpfulness?*, arXiv:2402.07282. https://arxiv.org/abs/2402.07282
29. *Can You Detect the Difference?* Stylometric comparison of diffusion- and autoregressive-generated text, arXiv:2507.10475. https://arxiv.org/html/2507.10475
30. *Gotcha GPT: Ensuring the Integrity in Academic Writing* (perplexity/burstiness and sentence-length variance), PMC11558662. https://pmc.ncbi.nlm.nih.gov/articles/PMC11558662/
31. *Contrasting Linguistic Patterns in Human and LLM-Generated Text*, arXiv:2308.09067. https://ar5iv.labs.arxiv.org/html/2308.09067v1
32. *Counter Turing Test CT²: AI-Generated Text Detection is Not as Easy as You May Think*, arXiv:2310.05030. https://arxiv.org/abs/2310.05030
33. Gary Rivlin, "The Rise and Fall of Inflection's AI Chatbot, Pi," *IEEE Spectrum* (1 Apr 2025). https://spectrum.ieee.org/inflection-ai-pi
34. Google for Developers, *Create a persona* (Conversation Design). https://developers.google.com/assistant/conversation-design/create-a-persona
35. *Persona Drift Across Long Multi-Turn Conversations with Large Language Models*, clawRxiv preprint 2604.01980. https://clawrxiv.io/abs/2604.01980
36. Meta AI system prompt archive (audited prompts), used only as corroboration of observed product behavior. https://systempromptindex.ai/gallery/meta

**Confidence note.** High confidence for the direction of findings 1–5 and for the failure-mode mechanisms; moderate confidence for specific effect sizes, because several are from single studies with different tasks and models, and a few are preprints or vendor analyses. Low confidence / not found: written fillers as a human-likeness technique, a specific "As for…" preface effect, and any head-to-head ranking of the three factors named in the bottom line.

session_id: local-77f014cbe940beac39241ffe7c6855a35bbd285e564e759d6c82b8e247e15e52
