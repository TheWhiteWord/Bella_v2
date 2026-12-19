"""Profile model — named persona selections over the category catalog.

A profile (`Bella/src/config/profiles/<name>.yaml`) is a named persona
definition: which preset / edited-preset / custom units each PERSONA
category contributes, plus TTS model/voice overrides (passed to
RemoteTTS by main.py; the voice is validated against the endpoint's
list by the async `validate_tts()`, run eagerly at app startup and at
evaluation start — not at profile load, because the list requires the
endpoint). Exactly one profile in the directory is
`active: true`; the composer (`config_manager.PromptConfig`) consumes
the active profile's selections for the two persona expansion branches
(required-single, multi) of `effective_texts()`. Core `fixed`
categories ignore the profile entirely.

Absent selection = the catalog's declared default: required-single ->
its only preset; multi -> all presets in declared order ([R3]:
optional is not neutral; defaults are declared by the catalog's
shape). An absent category is NOT an error.

Load-time validation is fail-loud (`ProfileConfigError`): exactly one
active profile; core/persona id collision in the catalog; unknown
category/preset ids in selections; selection shapes that do not match
the category kind; multi count over the category's `limit`; mutually
opposing presets (catalog `opposes:` preset metadata); custom/edited
persona text must pass spoken-form normalization (markdown emphasis,
lists, emoji, URLs, and SSML-ish tags are forbidden — persona text is
spoken, every token is vocalized; [R3] guardrail).

Advisories never fail the load and are reported via `warnings()`:
per-category char budgets (`budget_units` / `budget_total` catalog
metadata) and multi selections under the category's `advise`d count.
Cross-category tension data ships EMPTY until PH3 designs the full
category set (nothing to warn about yet).

Scalar-shaped selections (variant/optional forms, e.g. `length:
balanced` or `fillers: in`) are tolerated even when no category of
that kind exists — they become meaningful when PH3 adds the kinds to
the catalog and are ignored until then. A scalar against an EXISTING
persona category is still an error (persona selections are dict/list
shaped).
"""

import glob
import os
import re

import yaml

from src.inference import config as endpoint_config


class ProfileConfigError(Exception):
    """The profile layer cannot load or validate (fail-loud)."""


# Spoken-form normalization for persona text: every token is spoken
# ([R3] guardrail), so markdown, lists, emoji, URLs, and SSML-ish tags
# are forbidden. Plain punctuation (apostrophes, dashes, colons) stays
# legal.
_SPOKEN_FORM_VIOLATIONS = (
    ("bullet or numbered list", re.compile(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+")),
    ("markdown emphasis (* or _)", re.compile(r"[*_]")),
    ("emoji", re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")),
    ("URL", re.compile(r"\b(?:https?://|www\.)\S+")),
    ("SSML-ish tag (<...>)", re.compile(r"<[^>]+>")),
)

# Cross-category tension data ships EMPTY until PH3 designs the full
# category set; `warnings()` will report these once populated.
TENSIONS = []


def _spoken_form_violations(text):
    """Construct names found in text, in declaration order."""
    return [name for name, pattern in _SPOKEN_FORM_VIOLATIONS if pattern.search(text)]


class ProfileConfig:
    """The active persona profile, validated against the catalog."""

    def __init__(self, profiles_dir: str = None, catalog_path: str = None):
        """Load every profiles/*.yaml and validate the active one.

        Args:
            profiles_dir (str, optional): Directory of profile YAML files.
                Defaults to the config profiles directory.
            catalog_path (str, optional): Path to the category catalog
                (prompts.yaml) selections are validated against. Defaults
                to the config prompts.yaml.
        """
        base = os.path.dirname(os.path.dirname(__file__))
        if profiles_dir is None:
            profiles_dir = os.path.join(base, "config", "profiles")
        if catalog_path is None:
            catalog_path = os.path.join(base, "config", "prompts.yaml")
        self.profiles_dir = profiles_dir
        self.catalog_path = catalog_path

        with open(catalog_path, "r") as f:
            catalog = yaml.safe_load(f)
        prompt = catalog["prompt"]
        self._core = prompt.get("core") or {}
        self._persona = prompt.get("persona") or {}
        collisions = sorted(set(self._core) & set(self._persona))
        if collisions:
            raise ProfileConfigError(
                f"category id collision between core and persona sections "
                f"of catalog {catalog_path}: {collisions} (ids must be "
                f"unique across both sections)"
            )

        self._load_active_profile()
        self._warnings = []
        self._validate_selections()
        self._validate_effective_units()

    # -- loading ---------------------------------------------------------

    def _load_active_profile(self):
        files = sorted(glob.glob(os.path.join(self.profiles_dir, "*.yaml")))
        if not files:
            raise ProfileConfigError(
                f"no profile files found in {self.profiles_dir}"
            )
        loaded = []
        for path in files:
            with open(path, "r") as f:
                loaded.append((path, yaml.safe_load(f)))
        override = os.getenv("BELLA_PROFILE")
        active = [(path, data) for path, data in loaded
                  if isinstance(data, dict) and data.get("name") == override] if override else []
        if not active and override:
            active = [(path, data) for path, data in loaded
                      if os.path.splitext(os.path.basename(path))[0] == override]
        if not active:
            active = [(path, data) for path, data in loaded
                      if isinstance(data, dict) and data.get("active")]
        if not active:
            raise ProfileConfigError(
                f"no active profile (active: true) in {self.profiles_dir}; "
                f"files: {[os.path.basename(p) for p in files]}"
            )
        if len(active) > 1:
            raise ProfileConfigError(
                f"multiple active profiles in {self.profiles_dir}: "
                f"{[os.path.basename(p) for p, _ in active]}; exactly one "
                f"profile must be active"
            )
        self.profile_path, self.profile = active[0]
        self.name = (self.profile.get("name")
                     or os.path.splitext(os.path.basename(self.profile_path))[0])
        raw = self.profile.get("selections")
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ProfileConfigError(
                f"selections in {self.profile_path} must be a mapping, "
                f"got {type(raw).__name__}"
            )
        self._selections = raw

    # -- catalog helpers -------------------------------------------------

    def _category(self, category_id):
        return self._persona[category_id]

    def _preset_data(self, category_id):
        """(preset_id -> text, preset_id -> opposing ids) for a category.

        Preset values are plain strings, or mappings carrying
        `text` plus optional `opposes:` metadata.
        """
        texts, opposes = {}, {}
        for preset_id, preset in (self._category(category_id).get("presets") or {}).items():
            if isinstance(preset, dict):
                texts[preset_id] = preset["text"]
                opposes[preset_id] = list(preset.get("opposes") or [])
            else:
                texts[preset_id] = preset
                opposes[preset_id] = []
        return texts, opposes

    # -- accessors --------------------------------------------------------

    def selections(self) -> dict:
        """The active profile's raw selections mapping ({}, never None)."""
        return self._selections

    def tts(self) -> dict:
        """TTS overrides; empty/null values keep the .env defaults."""
        return dict(self.profile.get("tts") or {})

    async def validate_tts(self) -> None:
        """Validate the profile's TTS voice against the endpoint's list.

        Async by necessity: the voice list comes from the endpoint
        (GET /v1/audio/voices via inference config's list_voices). Runs
        eagerly at app startup (validate_endpoints) and at evaluation
        start, so a bad profile voice fails early with the available
        list instead of surfacing mid-conversation.

        No-op when the profile leaves the voice null (a model override
        alone changes the synthesis model; only a voice can be checked
        against the voices route). The queried model is the profile's
        tts.model when set, else the .env default (config.tts_model()).
        Mirrors RemoteTTS.check(): an endpoint without the voices route
        (empty list) is tolerated — voice listing is a nicety.

        Raises:
            ProfileConfigError: The profile voice is set but absent
                from the endpoint's list (message lists the available
                voices, same shape as RemoteTTS's voice error).
        """
        tts = self.tts()
        voice = tts.get("voice")
        if not voice:
            return
        target_model = tts.get("model") or endpoint_config.tts_model()
        voices = await endpoint_config.list_voices(target_model, "tts")
        if voices and voice not in voices:
            raise ProfileConfigError(
                f"Voice '{voice}' is not available for model "
                f"'{target_model}'. Available voices: {voices}"
            )

    def warnings(self) -> list:
        """Advisories (over-budget, under-advise, cross-category tension).

        Budget and advise warnings are computed at load; TENSIONS ships
        empty until PH3 populates the tension data.
        """
        return list(self._warnings)

    def selected_units(self, category_id: str) -> list:
        """Ordered effective texts a persona category contributes.

        Absent selection -> the catalog's declared default
        (required-single: its only preset; multi: all presets in
        declared order). Explicit selections resolve preset /
        edited-preset / custom entries in list order.

        Args:
            category_id (str): A persona category id from the catalog.

        Returns:
            list[str]: The category's effective texts, in order.

        Raises:
            ProfileConfigError: Not a persona category, or the category
                has no selection and no unambiguous default.
        """
        if category_id not in self._persona:
            raise ProfileConfigError(
                f"unknown persona category id {category_id!r} (profile "
                f"{self.profile_path})"
            )
        category = self._category(category_id)
        kind = category["kind"]
        texts, _ = self._preset_data(category_id)
        selection = self._selections.get(category_id)
        if kind == "required-single":
            if selection is None:
                if len(texts) != 1:
                    raise ProfileConfigError(
                        f"category {category_id!r} has no selection in "
                        f"{self.profile_path} and no unambiguous default "
                        f"({len(texts)} presets declared); select a preset "
                        f"or provide custom text"
                    )
                return [next(iter(texts.values()))]
            if "custom" in selection:
                return [selection["custom"]]
            return [selection.get("text", texts[selection["preset"]])]
        if kind == "multi":
            if selection is None:
                return list(texts.values())
            units = []
            for entry in selection:
                if "custom" in entry:
                    units.append(entry["custom"])
                else:
                    units.append(entry.get("text", texts[entry["preset"]]))
            return units
        raise ProfileConfigError(
            f"category {category_id!r} has kind {kind!r}, which the profile "
            f"layer does not select for yet (profile {self.profile_path})"
        )

    def _selected_preset_ids(self, category_id) -> list:
        """Preset ids the category's selection names (edited included)."""
        selection = self._selections.get(category_id)
        if selection is None:
            texts, _ = self._preset_data(category_id)
            return list(texts)
        entries = selection if isinstance(selection, list) else [selection]
        return [entry["preset"] for entry in entries if "preset" in entry]

    # -- validation ------------------------------------------------------

    def _validate_selections(self):
        """Validate explicit selections (shape, ids, spoken form)."""
        for category_id, selection in self._selections.items():
            if not isinstance(selection, (dict, list)):
                if category_id in self._persona:
                    raise ProfileConfigError(
                        f"selection for {category_id!r} in "
                        f"{self.profile_path} is scalar, but the category is "
                        f"a persona category (kind "
                        f"{self._category(category_id)['kind']!r}); persona "
                        f"selections are mapping/list shaped"
                    )
                # scalar (variant/optional-shaped) on a core or unknown
                # category: tolerated, ignored until the kind exists
                continue
            if category_id in self._core:
                raise ProfileConfigError(
                    f"selection for {category_id!r} in "
                    f"{self.profile_path} targets a core category (kind "
                    f"{self._core[category_id].get('kind')!r}), which is not "
                    f"persona-selectable"
                )
            if category_id not in self._persona:
                raise ProfileConfigError(
                    f"unknown category id {category_id!r} in selections of "
                    f"{self.profile_path}"
                )
            kind = self._category(category_id)["kind"]
            if isinstance(selection, list) and kind != "multi":
                raise ProfileConfigError(
                    f"selection for {category_id!r} in "
                    f"{self.profile_path} is a list, but the category kind "
                    f"is {kind!r} (multi expects a list)"
                )
            if isinstance(selection, dict) and kind != "required-single":
                raise ProfileConfigError(
                    f"selection for {category_id!r} in "
                    f"{self.profile_path} is a mapping, but the category "
                    f"kind is {kind!r} (required-single expects a mapping)"
                )
            self._validate_entries(category_id, selection)

    def _validate_entries(self, category_id, selection):
        texts, _ = self._preset_data(category_id)
        entries = selection if isinstance(selection, list) else [selection]
        seen_presets = set()
        for entry in entries:
            if not isinstance(entry, dict) or not entry:
                raise ProfileConfigError(
                    f"selection entry for {category_id!r} in "
                    f"{self.profile_path} must be a non-empty mapping with "
                    f"preset and/or custom keys, got {entry!r}"
                )
            has_preset = "preset" in entry
            has_custom = "custom" in entry
            if has_preset and has_custom:
                raise ProfileConfigError(
                    f"selection entry for {category_id!r} in "
                    f"{self.profile_path} declares both preset and custom; "
                    f"choose one"
                )
            if not has_preset and not has_custom:
                raise ProfileConfigError(
                    f"selection entry for {category_id!r} in "
                    f"{self.profile_path} declares neither preset nor custom"
                )
            if has_preset:
                preset_id = entry["preset"]
                if preset_id not in texts:
                    raise ProfileConfigError(
                        f"unknown preset id {preset_id!r} for category "
                        f"{category_id!r} in {self.profile_path} (known: "
                        f"{sorted(texts)})"
                    )
                if preset_id in seen_presets:
                    raise ProfileConfigError(
                        f"preset {preset_id!r} selected more than once for "
                        f"category {category_id!r} in {self.profile_path}"
                    )
                seen_presets.add(preset_id)
                text = entry.get("text", texts[preset_id])
                origin = "edited preset"
            else:
                text = entry["custom"]
                origin = "custom"
            if not isinstance(text, str) or not text.strip():
                raise ProfileConfigError(
                    f"{origin} text for category {category_id!r} in "
                    f"{self.profile_path} is empty"
                )
            violations = _spoken_form_violations(text)
            if violations:
                raise ProfileConfigError(
                    f"{origin} text for category {category_id!r} in "
                    f"{self.profile_path} contains forbidden spoken-form "
                    f"constructs: {', '.join(violations)} (persona text is "
                    f"spoken aloud)"
                )

    def _validate_effective_units(self):
        """Limits and advisories over each persona category's effective
        units (defaults materialized, so bad catalogs fail too)."""
        for category_id, category in self._persona.items():
            kind = category.get("kind")
            units = self.selected_units(category_id)
            if kind == "multi":
                limit = category.get("limit")
                if limit is not None and len(units) > int(limit):
                    raise ProfileConfigError(
                        f"category {category_id!r} selects {len(units)} "
                        f"units, over its limit of {limit} (profile "
                        f"{self.profile_path})"
                    )
                selected = set(self._selected_preset_ids(category_id))
                _, opposes = self._preset_data(category_id)
                for preset_id, others in opposes.items():
                    for other in others:
                        if other in selected and preset_id in selected:
                            raise ProfileConfigError(
                                f"opposing presets {preset_id!r} and "
                                f"{other!r} are both selected for category "
                                f"{category_id!r} in {self.profile_path}"
                            )
                advise = category.get("advise")
                if advise is not None and len(units) < int(advise):
                    self._warnings.append(
                        f"category {category_id!r}: {len(units)} units "
                        f"selected, advised {advise}"
                    )
            budget_units = category.get("budget_units")
            if budget_units is not None:
                for text in units:
                    if len(text) > int(budget_units):
                        self._warnings.append(
                            f"category {category_id!r}: unit text over "
                            f"budget_units ({len(text)} > {budget_units} chars)"
                        )
            budget_total = category.get("budget_total")
            if budget_total is not None:
                total = sum(len(text) for text in units)
                if total > int(budget_total):
                    self._warnings.append(
                        f"category {category_id!r}: effective texts over "
                        f"budget_total ({total} > {budget_total} chars)"
                    )
