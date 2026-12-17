"""Offline safety net: behavioral probes speak CATEGORY ids.

evaluation/llm/behavioral.py resolves every probe against the ACTIVE
PROFILE's composed categories (PromptConfig.composed_categories()) —
not against catalog presets, so a profile variation changes what is
judged, with zero drift between what the model hears and what it is
judged against. This test pins that contract offline: every test
declares probes, every probed category is composed by the active
profile with non-empty texts, the case-load validation passes, and
the secondary template interpolates to non-empty text. If it fails,
the cases file and the active profile have drifted apart — fix one
or the other before running the suite.

No live-endpoint code is executed: behavioral.py is imported only for
load_cases()/validation/question helpers (module import defines
functions and constants; it makes no network calls).
"""
import sys
from pathlib import Path

# behavioral.py inserts these two paths itself at import time; repeat
# them here so a plain `import behavioral` works under pytest collection
# without changing the module's structure.
REPO_ROOT = Path(__file__).resolve().parents[3]
for _path in (REPO_ROOT / "Bella", REPO_ROOT / "evaluation" / "llm"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import behavioral  # noqa: E402  (self-bootstraps its repo paths)

from src.llm.config_manager import PromptConfig  # noqa: E402


def _composed():
    return PromptConfig().composed_categories()


def _probed_categories(cases):
    ids = set()
    for test in cases["tests"]:
        ids.update(test["probes"]["primary"])
        ids.update(test["probes"]["secondary"])
    return ids


def test_every_test_declares_probes():
    cases = behavioral.load_cases()
    assert cases["tests"], "behavioral_cases.yaml has no tests"
    for test in cases["tests"]:
        primary = test["probes"]["primary"]
        presence = test["probes"].get("presence") or []
        secondary = test["probes"]["secondary"]
        assert set(primary) | set(presence) | set(secondary), (
            f"test {test['id']} declares no probes"
        )


def test_legacy_unit_machinery_is_gone():
    cases = behavioral.load_cases()
    # the hand-maintained profile map and the per-unit template key are
    # deleted by design (PH4); the secondary template speaks categories
    assert "profile" not in cases
    assert "judge_question" not in cases
    assert "{category}" in cases["secondary_template"]


def test_probed_categories_exist_in_composed_set():
    cases = behavioral.load_cases()
    composed = _composed()
    for category in sorted(_probed_categories(cases)):
        assert category in composed, (
            f"probed category {category} is not composed by the active "
            f"profile"
        )
        assert composed[category], (
            f"probed category {category} composes no effective texts"
        )


def test_case_load_validation_passes_on_the_active_profile():
    cases = behavioral.load_cases()
    # no raise — the shipped cases and the active profile agree
    behavioral.validate_cases(cases, _composed())


def test_needs_history_names_probed_categories():
    cases = behavioral.load_cases()
    for test in cases["tests"]:
        declared = (set(test["probes"]["primary"])
                    | set(test["probes"]["secondary"]))
        for category in test["probes"].get("needs_history") or []:
            assert category in declared, (
                f"test {test['id']}: needs_history names unprobed "
                f"category {category}"
            )


def test_secondary_template_interpolates_non_empty_text():
    cases = behavioral.load_cases()
    template = cases["secondary_template"]
    composed = _composed()
    for category, texts in composed.items():
        question = behavioral.judge_question(
            "any_test", category, "secondary", composed, template)
        assert question.strip(), f"empty question for {category}"
        assert "{category}" not in question
        # the category's first text is part of the question
        assert texts[0].rstrip(".") in question, category
