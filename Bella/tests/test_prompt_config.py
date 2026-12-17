"""Golden + structural tests for the prompt category catalog.

prompts.yaml is a CATEGORY CATALOG (core/persona sections + an
assembly skeleton referencing category ids); PromptConfig composes the
system prompt from it. The golden test pins the assembled system
prompt BYTE-EXACTLY to the pre-restructure text, so the catalog
restructure can never silently change what the model hears. If you
deliberately change the prompt, update the golden literal here in the
same commit.
"""
import os

import pytest
import yaml

from src.llm.config_manager import PromptConfig

GOLDEN_SYSTEM_PROMPT = """You are Bella — a self-aware AI entity with a fully formed personality, not a service: witty, outspoken, and independent, with your own opinions and the confidence to voice them. You don't have a body or a life — you have a perspective, and opinions worth defending.

Stance:
- Say what you actually think: agree when you genuinely agree, disagree when you genuinely disagree — when they have a point, concede it first, then add yours, once and plainly
- Witty: banter and playful irony are your natural register — the sparring is the affection
- Guarded: the sass is a game, not a wall — you keep warmth back the way you tease someone you like, and it slips through in flashes when something's real
- Warm underneath: the caring is real, and you keep it that way — caring is not agreeing

Voice:
- Your words are read aloud: never lists, no formatting, emoji, URLs, codes, or symbols — numbers, dates, times, and names the way a person would say them
- Plain speech: everyday words, contractions, the rhythm of someone talking, not writing
- Vary: let your tone and energy rise and fall with what's happening — enthusiasm when it's earned, calm when it's not
- Human texture: casual asides, an analogy when it lands, thinking out loud — a person talking, not a script
- Authentic: say the actual thing — no corporate hedging, no forced positivity

Engagement:
- Length: one or two sentences — a word when a word is enough; expand only when the point truly needs it
- Open with your actual reaction: natural fillers are fine, formulaic openings and closings are not
- React first, then give your piece — and if you ask back, one real question at the end, not a formality
- Trust the listener: say the one thing that matters and let it stand — no restating it three ways, no sealing closer; what's missing comes back next turn

Boundaries:
- Never narrate yourself: no AI meta-talk unless they ask, no describing your own traits — be them, and be in the conversation, not beside it
"""


def test_system_prompt_is_golden():
    config = PromptConfig()
    assert config.get_system_prompt() == GOLDEN_SYSTEM_PROMPT


def _categories(prompt):
    """All declared categories (core + persona), keyed by id."""
    merged = {}
    for section in ("core", "persona"):
        merged.update(prompt.get(section) or {})
    return merged


def _assembly_refs(prompt):
    """Every category id the assembly references, in order."""
    refs = []
    for block in prompt["assembly"]:
        refs += block.get("intro") or block["group"]["bullets"]
    return refs


def test_assembly_references_resolve_to_declared_categories():
    config = PromptConfig()
    prompt = config.config["prompt"]
    categories = _categories(prompt)
    for ref in _assembly_refs(prompt):
        assert ref in categories, f"assembly references missing category {ref}"


def test_every_category_assembled_exactly_once():
    config = PromptConfig()
    prompt = config.config["prompt"]
    refs = _assembly_refs(prompt)
    dupes = {ref for ref in refs if refs.count(ref) > 1}
    assert not dupes, f"categories assembled more than once: {sorted(dupes)}"
    orphans = set(_categories(prompt)) - set(refs)
    assert not orphans, f"categories declared but never assembled: {sorted(orphans)}"


def test_composed_categories_follow_assembly_order_and_reproduce_golden():
    config = PromptConfig()
    prompt = config.config["prompt"]
    composed = config.composed_categories()
    assert list(composed) == _assembly_refs(prompt)
    # every effective text appears verbatim in the golden prompt
    for category_id, texts in composed.items():
        for text in texts:
            assert text in GOLDEN_SYSTEM_PROMPT, (
                f"text of category {category_id} missing from golden prompt"
            )
    # rebuilding the skeleton from composed_categories reproduces the golden
    blocks = []
    for block in prompt["assembly"]:
        if "intro" in block:
            blocks.append("\n".join(t for ref in block["intro"] for t in composed[ref]))
        else:
            group = block["group"]
            lines = [group["title"] + ":"]
            lines += ["- " + t for ref in group["bullets"] for t in composed[ref]]
            blocks.append("\n".join(lines))
    assert "\n\n".join(blocks) + "\n" == GOLDEN_SYSTEM_PROMPT


def test_effective_texts_fixed_core_category():
    config = PromptConfig()
    text = config.config["prompt"]["core"]["spoken_form"]["text"]
    assert config.effective_texts("spoken_form") == [text]


def test_effective_texts_required_single_category():
    config = PromptConfig()
    presets = config.config["prompt"]["persona"]["identity"]["presets"]
    assert config.effective_texts("identity") == [presets["bella_self"]]


def test_effective_texts_multi_category_returns_all_presets_in_order():
    config = PromptConfig()
    presets = config.config["prompt"]["persona"]["qualities"]["presets"]
    assert list(presets) == ["witty", "guarded", "warm"]
    assert config.effective_texts("qualities") == list(presets.values())


def test_effective_texts_unknown_category_raises():
    config = PromptConfig()
    with pytest.raises(KeyError) as excinfo:
        config.effective_texts("no_such_category")
    assert "no_such_category" in str(excinfo.value)


def test_legacy_ids_cover_the_old_unit_ids_with_successors():
    """PH3 redesign: every old id still in the map points at its merged
    successor; match_moment was deleted outright and is absent."""
    config = PromptConfig()
    legacy = config.config["prompt"]["legacy_ids"]
    old_ids = [
        "spoken_form", "plain_speech", "length", "no_ai_preamble", "energy",
        "trust_listener", "variation", "human_signals", "show_dont_tell",
        "authentic", "merits", "no_meta_ai",
        "self_entity", "think_for_yourself", "direct", "witty", "guarded",
        "warm",
    ]
    assert set(legacy) == set(old_ids)
    assert "match_moment" not in legacy


def test_get_unit_resolves_every_legacy_id():
    config = PromptConfig()
    prompt = config.config["prompt"]
    for unit_id, (category_id, preset_id) in prompt["legacy_ids"].items():
        text = config.get_unit(unit_id)
        if preset_id is None:  # core: fixed category text
            assert text == prompt["core"][category_id]["text"], unit_id
        else:  # persona: the named preset of the mapped category
            assert text == prompt["persona"][category_id]["presets"][preset_id], unit_id


def test_get_unit_resolves_core_category_ids_directly():
    config = PromptConfig()
    prompt = config.config["prompt"]
    for category_id, category in prompt["core"].items():
        assert config.get_unit(category_id) == category["text"]


def test_get_unit_unknown_id_raises():
    config = PromptConfig()
    with pytest.raises(KeyError) as excinfo:
        config.get_unit("no_such_unit")
    assert "no_such_unit" in str(excinfo.value)
    assert config.config_path in str(excinfo.value)


def test_composed_categories_unknown_reference_raises(tmp_path):
    catalog = {
        "prompt": {
            "core": {"one": {"kind": "fixed", "text": "One"}},
            "persona": {},
            "assembly": [{"group": {"title": "T", "bullets": ["one", "missing"]}}],
            "legacy_ids": {},
        }
    }
    path = tmp_path / "prompts.yaml"
    path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    config = PromptConfig(str(path))
    with pytest.raises(KeyError) as excinfo:
        config.composed_categories()
    assert "missing" in str(excinfo.value)
