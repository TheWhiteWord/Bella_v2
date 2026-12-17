"""Offline safety net for the behavioral harness's legacy unit ids.

evaluation/llm/behavioral.py still speaks OLD flat unit ids: each test's
`probes:` list and the hand-maintained `profile:` map in
behavioral_cases.yaml reference them, resolved at runtime through
PromptConfig.get_unit() (the `legacy_ids:` shim over the PH1 category
catalog in src/config/prompts.yaml). Until PH4 re-couples the harness
to category ids, this test pins the contract offline: every unit id
the harness can look up resolves to the catalog's own non-empty text.
If it fails, the catalog and the test set have drifted apart — fix one
or the other before running the behavioral suite.

No live-endpoint code is executed: behavioral.py is imported only for
load_cases() (module import defines functions and constants; it makes
no network calls).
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


def _catalog_text(config: PromptConfig, unit_id: str) -> str:
    """The text the catalog holds for a legacy unit id."""
    prompt = config.config["prompt"]
    category_id, preset_id = prompt["legacy_ids"][unit_id]
    if preset_id is None:
        return prompt["core"][category_id]["text"]
    return prompt["persona"][category_id]["presets"][preset_id]


def _assert_resolves_to_catalog_text(config, unit_ids):
    for unit_id in sorted(unit_ids):
        text = config.get_unit(unit_id)  # KeyError => harness/catalog drift
        assert text.strip(), f"unit {unit_id} resolves to empty text"
        assert text == _catalog_text(config, unit_id), (
            f"unit {unit_id}: get_unit() text does not match the catalog"
        )


def test_every_test_declares_probes():
    cases = behavioral.load_cases()
    assert cases["tests"], "behavioral_cases.yaml has no tests"
    for test in cases["tests"]:
        assert test.get("probes"), f"test {test.get('id')} declares no probes"


def test_profile_map_unit_ids_resolve_through_get_unit():
    config = PromptConfig()
    cases = behavioral.load_cases()
    profile_ids = {
        unit_id for units in cases["profile"].values() for unit_id in units
    }
    assert profile_ids, "profile map declares no unit ids"
    _assert_resolves_to_catalog_text(config, profile_ids)


def test_probe_unit_ids_resolve_through_get_unit():
    config = PromptConfig()
    cases = behavioral.load_cases()
    probe_ids = {
        unit_id for test in cases["tests"] for unit_id in test["probes"]
    }
    assert probe_ids, "no test probes any unit"
    _assert_resolves_to_catalog_text(config, probe_ids)


def test_probed_units_are_declared_in_the_profile_map():
    cases = behavioral.load_cases()
    profile_ids = {
        unit_id for units in cases["profile"].values() for unit_id in units
    }
    probe_ids = {
        unit_id for test in cases["tests"] for unit_id in test["probes"]
    }
    # collect() rolls verdicts up per category via the profile map; a probed
    # unit missing from it would fall out of every rollup.
    assert probe_ids <= profile_ids, (
        f"units probed but absent from the profile map: "
        f"{sorted(probe_ids - profile_ids)}"
    )
