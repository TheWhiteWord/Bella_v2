"""Tests for the profile layer (PH2TSK1): ProfileConfig + composer wiring.

A profile (Bella/src/config/profiles/<name>.yaml, exactly one active)
drives persona-category expansion in PromptConfig.effective_texts().
The shipped default profile composes BYTE-IDENTICALLY to the pre-PH2
prompt (pinned against the golden literal from test_prompt_config.py,
imported — not copied). Second profiles (edited preset, custom unit,
reordered/trimmed multi) compose deterministically; load-time
validation fails loudly (limits, unknown ids, opposing presets,
spoken-form violations), while budgets and advised counts only warn.
"""
import sys
from pathlib import Path

import pytest
import yaml

from src.llm.config_manager import PromptConfig
from src.llm.profile_manager import ProfileConfig, ProfileConfigError

# import the golden literal from the prompt tests (never copy it)
TESTS_DIR = Path(__file__).resolve().parents[1]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
from test_prompt_config import GOLDEN_SYSTEM_PROMPT  # noqa: E402


def write_catalog(tmp_path, prompt) -> str:
    """Write a synthetic catalog (prompts.yaml shape) and return its path."""
    path = tmp_path / "prompts.yaml"
    path.write_text(yaml.safe_dump({"prompt": prompt}), encoding="utf-8")
    return str(path)


def write_profiles(tmp_path, profiles) -> str:
    """Write profile files ({filename: data}) and return the dir path."""
    pdir = tmp_path / "profiles"
    pdir.mkdir(exist_ok=True)
    for fname, data in profiles.items():
        (pdir / fname).write_text(yaml.safe_dump(data), encoding="utf-8")
    return str(pdir)


def profile_data(name, selections=None):
    data = {"name": name, "active": True, "tts": {"model": None, "voice": None}}
    if selections is not None:
        data["selections"] = selections
    return data


SYNTHETIC_CATALOG = {
    "core": {
        "tone": {"kind": "fixed", "text": "Speak plainly."},
    },
    "persona": {
        "identity": {
            "kind": "required-single",
            "presets": {
                "default_self": "I am the default self.",
                "spicy_self": "I am the spicy self.",
            },
        },
        "qualities": {
            "kind": "multi",
            "limit": 3,
            "advise": 2,
            "presets": {
                "bold": "Be bold.",
                "calm": "Stay calm.",
                "gentle": "Be gentle.",
            },
        },
    },
    "assembly": [
        {"intro": ["identity"]},
        {"group": {"title": "Traits", "bullets": ["qualities"]}},
        {"group": {"title": "Style", "bullets": ["tone"]}},
    ],
    "legacy_ids": {},
}


# -- default profile: byte-identity -------------------------------------

def test_default_profile_composes_golden():
    config = PromptConfig()
    assert config.get_system_prompt() == GOLDEN_SYSTEM_PROMPT
    assert config.profile.name == "bella"
    assert config.profile.selections() == {}
    assert config.profile.warnings() == []


def test_default_selections_materialize_catalog_defaults():
    config = PromptConfig()
    persona = config.config["prompt"]["persona"]
    assert config.effective_texts("identity") == [
        persona["identity"]["presets"]["bella_self"]
    ]
    assert config.effective_texts("qualities") == list(
        persona["qualities"]["presets"].values()
    )


def test_default_profile_tts_fields_keep_env_defaults():
    assert ProfileConfig().tts() == {"model": None, "voice": None}


# -- second profile: composition ---------------------------------------

def test_second_profile_composes_exact_text(tmp_path):
    catalog = write_catalog(tmp_path, SYNTHETIC_CATALOG)
    pdir = write_profiles(tmp_path, {
        "second.yaml": profile_data("second", {
            "identity": {
                "preset": "spicy_self",
                "text": "I am the spicy self, edited.",
            },
            "qualities": [
                {"preset": "gentle"},            # reordered + trimmed
                {"custom": "Always curious."},  # fully custom unit
            ],
            "tone": "plain",   # variant-shaped on a fixed core: tolerated
            "fillers": "in",   # optional-shaped on an absent category: tolerated
        }),
    })
    profile = ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    config = PromptConfig(config_path=catalog, profile=profile)
    expected = (
        "I am the spicy self, edited.\n"
        "\n"
        "Traits:\n"
        "- Be gentle.\n"
        "- Always curious.\n"
        "\n"
        "Style:\n"
        "- Speak plainly.\n"
    )
    assert config.get_system_prompt() == expected
    assert profile.warnings() == []
    # the tolerated scalar selections changed nothing on their own
    assert profile.tts() == {"model": None, "voice": None}


def test_dropping_a_quality_changes_exactly_that_line(tmp_path):
    pdir = write_profiles(tmp_path, {
        "no_witty.yaml": profile_data("no-witty", {
            "qualities": [
                {"preset": "guarded"},
                {"preset": "warm"},
            ],
        }),
    })
    config = PromptConfig(profile=ProfileConfig(profiles_dir=pdir))
    witty_line = next(
        line for line in GOLDEN_SYSTEM_PROMPT.splitlines()
        if line.startswith("- Witty:")
    )
    expected = "\n".join(
        line for line in GOLDEN_SYSTEM_PROMPT.splitlines() if line != witty_line
    ) + "\n"
    assert config.get_system_prompt() == expected
    assert config.profile.name == "no-witty"
    # 2 selected units < advise 3: exactly the under-advise advisory
    warnings = config.profile.warnings()
    assert len(warnings) == 1 and "advised 3" in warnings[0]


def test_scalar_selections_for_absent_kinds_are_tolerated(tmp_path):
    pdir = write_profiles(tmp_path, {
        "fwd.yaml": profile_data("forward-compat", {
            "length": "balanced",  # fixed core today: ignored
            "fillers": "in",       # absent category: ignored
        }),
    })
    config = PromptConfig(profile=ProfileConfig(profiles_dir=pdir))
    # ignored selections cannot change the composed prompt
    assert config.get_system_prompt() == GOLDEN_SYSTEM_PROMPT


# -- load errors (fail-loud, named) -------------------------------------

def test_no_profile_files_raises(tmp_path):
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=str(tmp_path / "empty"))
    assert "no profile files found" in str(excinfo.value)


def test_no_active_profile_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "a.yaml": profile_data("a"), "b.yaml": profile_data("b"),
    })
    write_profiles(tmp_path, {
        "a.yaml": {"name": "a", "active": False},
        "b.yaml": {"name": "b", "active": False},
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    message = str(excinfo.value)
    assert "no active profile" in message
    assert "a.yaml" in message and "b.yaml" in message


def test_two_active_profiles_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "a.yaml": profile_data("a"), "b.yaml": profile_data("b"),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    message = str(excinfo.value)
    assert "multiple active profiles" in message
    assert "a.yaml" in message and "b.yaml" in message


def test_unknown_preset_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"identity": {"preset": "nope"}}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "unknown preset id 'nope'" in str(excinfo.value)
    assert "identity" in str(excinfo.value)


def test_unknown_preset_in_multi_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"qualities": [{"preset": "zzz"}]}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "unknown preset id 'zzz'" in str(excinfo.value)


def test_unknown_category_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"mystery": {"preset": "x"}}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "unknown category id 'mystery'" in str(excinfo.value)


def test_selection_on_core_fixed_category_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"spoken_form": {"custom": "No formatting."}}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "core category" in str(excinfo.value)
    assert "spoken_form" in str(excinfo.value)


def test_scalar_on_persona_category_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"qualities": "bold"}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "qualities" in str(excinfo.value)
    assert "persona" in str(excinfo.value)


def test_multi_over_limit_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "qualities": [
                {"preset": "witty"},
                {"preset": "guarded"},
                {"preset": "warm"},
                {"custom": "Curious about everything."},
                {"custom": "Fond of terrible puns."},
                {"custom": "Collects obscure facts."},
            ],
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "over its limit" in str(excinfo.value)
    assert "qualities" in str(excinfo.value)


def test_list_selection_on_required_single_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"identity": [{"preset": "bella_self"}]}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "required-single" in str(excinfo.value)


def test_duplicate_preset_in_multi_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "qualities": [{"preset": "witty"}, {"preset": "witty"}],
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "more than once" in str(excinfo.value)


def test_opposing_presets_raises(tmp_path):
    catalog = write_catalog(tmp_path, {
        "core": {},
        "persona": {
            "qualities": {
                "kind": "multi",
                "limit": 3,
                "presets": {
                    "bold": {"text": "Be bold.", "opposes": ["meek"]},
                    "meek": "Stay meek.",
                    "calm": "Stay calm.",
                },
            },
        },
        "assembly": [
            {"group": {"title": "Traits", "bullets": ["qualities"]}},
        ],
        "legacy_ids": {},
    })
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "qualities": [{"preset": "bold"}, {"preset": "meek"}],
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    assert "opposing presets" in str(excinfo.value)
    assert "bold" in str(excinfo.value) and "meek" in str(excinfo.value)


def test_required_single_without_default_raises(tmp_path):
    catalog = write_catalog(tmp_path, SYNTHETIC_CATALOG)  # identity has 2 presets
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"qualities": [{"preset": "bold"}]}),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    assert "no unambiguous default" in str(excinfo.value)
    assert "identity" in str(excinfo.value)


def test_core_persona_id_collision_raises(tmp_path):
    catalog = write_catalog(tmp_path, {
        "core": {"tone": {"kind": "fixed", "text": "Speak plainly."}},
        "persona": {
            "tone": {
                "kind": "multi",
                "limit": 2,
                "presets": {"soft": "Speak softly."},
            },
        },
        "assembly": [],
        "legacy_ids": {},
    })
    pdir = write_profiles(tmp_path, {"p.yaml": profile_data("p")})
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    assert "collision" in str(excinfo.value)
    assert "tone" in str(excinfo.value)


# -- spoken-form normalization on custom/edited text -------------------

def test_custom_text_with_bullet_list_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "identity": {"custom": "- first point\n- second point"},
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    message = str(excinfo.value)
    assert "bullet or numbered list" in message
    assert "identity" in message


def test_custom_text_spoken_form_constructs_are_all_named(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "identity": {"custom": "Check https://example.com 😀 <break/>"},
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    message = str(excinfo.value)
    assert "URL" in message
    assert "emoji" in message
    assert "SSML-ish tag" in message


def test_edited_text_with_markdown_emphasis_raises(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "identity": {"preset": "bella_self", "text": "You are *Bella*."},
        }),
    })
    with pytest.raises(ProfileConfigError) as excinfo:
        ProfileConfig(profiles_dir=pdir)
    assert "markdown emphasis" in str(excinfo.value)


def test_plain_punctuation_in_custom_text_is_legal(tmp_path):
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {
            "identity": {"custom": "You are Bella — witty, outspoken; you don't hold back."},
        }),
    })
    profile = ProfileConfig(profiles_dir=pdir)
    config = PromptConfig(profile=profile)
    assert config.effective_texts("identity") == [
        "You are Bella — witty, outspoken; you don't hold back."
    ]


# -- advisories: budgets and advised counts ------------------------------

def test_over_budget_warns_but_composes(tmp_path):
    long_text = "This quality text is far beyond the tiny per-unit budget."
    catalog = write_catalog(tmp_path, {
        "core": {},
        "persona": {
            "qualities": {
                "kind": "multi",
                "limit": 3,
                "advise": 1,
                "budget_units": 10,
                "budget_total": 100,
                "presets": {"bold": "Be bold.", "calm": "Stay calm."},
            },
        },
        "assembly": [
            {"group": {"title": "Traits", "bullets": ["qualities"]}},
        ],
        "legacy_ids": {},
    })
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"qualities": [{"custom": long_text}]}),
    })
    profile = ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    config = PromptConfig(config_path=catalog, profile=profile)
    assert config.get_system_prompt() == "Traits:\n- " + long_text + "\n"
    warnings = profile.warnings()
    assert any("budget_units" in w for w in warnings)
    assert any("qualities" in w for w in warnings)
    assert not any("budget_total" in w for w in warnings)  # 57 < 100
    assert not any("advised" in w for w in warnings)  # 1 == advise


def test_under_advise_multi_warns(tmp_path):
    catalog = write_catalog(tmp_path, {
        "core": {},
        "persona": {
            "qualities": {
                "kind": "multi",
                "limit": 3,
                "advise": 3,
                "presets": {
                    "bold": "Be bold.",
                    "calm": "Stay calm.",
                    "gentle": "Be gentle.",
                },
            },
        },
        "assembly": [
            {"group": {"title": "Traits", "bullets": ["qualities"]}},
        ],
        "legacy_ids": {},
    })
    pdir = write_profiles(tmp_path, {
        "p.yaml": profile_data("p", {"qualities": [{"preset": "bold"}]}),
    })
    profile = ProfileConfig(profiles_dir=pdir, catalog_path=catalog)
    assert any("advised 3" in w for w in profile.warnings())
