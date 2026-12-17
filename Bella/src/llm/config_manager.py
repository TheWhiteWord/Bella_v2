"""Module for managing prompt configurations.

Model selection is endpoint-driven: model ids come from the inference
endpoint's /v1/models listing via src/inference/config.py (.env). This module
only owns the assistant's prompt configuration.

prompts.yaml is a CATEGORY CATALOG: the `core:` and `persona:` sections
declare categories (membership kind, text or presets, limits), and
`assembly:` is a group skeleton referencing category ids ONLY. The
category id is the stable identity — the assembled prompt and the
evaluation harness reference categories, never the variant chosen.
get_system_prompt() composes the assembly in order: an `intro:` entry
resolves a required-single category to its preset text; a `bullets:`
entry expands a category (fixed core -> its one text, multi persona ->
all presets in declared order). `legacy_ids:` maps the old flat unit
ids to [category, preset-or-null] so the evaluation harness
(evaluation/llm/behavioral.py) keeps resolving the exact instruction
text the model actually received until it is re-coupled to categories.
The assembled text is byte-pinned by Bella/tests/test_prompt_config.py.
"""

import os
import yaml

class PromptConfig:
    def __init__(self, config_path: str = None):
        """Initialize prompt configuration manager.

        Args:
            config_path (str, optional): Path to prompts.yaml config file.
                If None, uses default path in config directory.
        """
        if config_path is None:
            config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "prompts.yaml")

        self.config_path = config_path
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)

    def _categories(self) -> dict:
        """All declared categories (core + persona), keyed by id."""
        prompt = self.config["prompt"]
        categories = {}
        for section in ("core", "persona"):
            for category_id, category in (prompt.get(section) or {}).items():
                categories[category_id] = category
        return categories

    def effective_texts(self, category_id: str) -> list:
        """The instruction texts a category currently contributes, in order.

        fixed -> its one text; required-single -> its first/only preset
        (profile selections arrive in PH2); multi -> ALL preset texts
        in declared order.

        Args:
            category_id (str): A category id declared under core or persona.

        Returns:
            list[str]: The category's effective instruction texts.

        Raises:
            KeyError: The id is not a declared category.
        """
        categories = self._categories()
        if category_id not in categories:
            raise KeyError(
                f"unknown category id {category_id!r} in prompt catalog {self.config_path}"
            )
        category = categories[category_id]
        kind = category["kind"]
        if kind == "fixed":
            return [category["text"]]
        if kind == "required-single":
            return [next(iter(category["presets"].values()))]
        if kind == "multi":
            return list(category["presets"].values())
        raise ValueError(
            f"unsupported category kind {kind!r} for category {category_id!r}"
        )

    def composed_categories(self) -> dict:
        """Categories in assembly order with their effective texts.

        The evaluation-facing surface: which categories exist in the
        live prompt and what do they each say.

        Returns:
            dict[str, list[str]]: Insertion-ordered {category_id: [texts]}.

        Raises:
            KeyError: The assembly references an unknown category id
                (the id is named in the error).
        """
        categories = self._categories()
        composed = {}
        for block in self.config["prompt"]["assembly"]:
            refs = block.get("intro") or block["group"]["bullets"]
            for ref in refs:
                if ref not in categories:
                    raise KeyError(
                        f"assembly references unknown category id {ref!r} "
                        f"in prompt catalog {self.config_path}"
                    )
                composed[ref] = self.effective_texts(ref)
        return composed

    def get_system_prompt(self) -> str:
        """Get the assistant's system prompt, composed from categories.

        Same composition contract as before the catalog restructure:
        intro lines first, then `Title:` groups with `- ` bullets,
        blocks separated by blank lines, one trailing newline.

        Returns:
            str: The system prompt text
        """
        prompt = self.config['prompt']
        blocks = []
        for block in prompt['assembly']:
            if 'intro' in block:
                texts = (text for ref in block['intro'] for text in self.effective_texts(ref))
                blocks.append('\n'.join(texts))
            else:
                group = block['group']
                lines = [group['title'] + ':']
                lines.extend('- ' + text
                             for ref in group['bullets']
                             for text in self.effective_texts(ref))
                blocks.append('\n'.join(lines))
        return '\n\n'.join(blocks) + '\n'

    def get_unit(self, unit_id: str) -> str:
        """Get one OLD unit id's instruction text via the legacy map.

        The evaluation harness still references the pre-catalog flat
        unit ids; `legacy_ids:` maps each to [category, preset-or-null].
        A core category id also resolves directly to its text.

        Args:
            unit_id (str): An old unit id (or a core category id).

        Returns:
            str: The unit's instruction text.

        Raises:
            KeyError: The id is neither a legacy id nor a core category
                id (the id and the catalog path are named in the error).
        """
        prompt = self.config["prompt"]
        legacy = prompt.get("legacy_ids") or {}
        if unit_id in legacy:
            category_id, preset_id = legacy[unit_id]
            if preset_id is None:
                return self.effective_texts(category_id)[0]
            return self._categories()[category_id]["presets"][preset_id]
        if unit_id in (prompt.get("core") or {}):
            return self.effective_texts(unit_id)[0]
        raise KeyError(
            f"unknown unit id {unit_id!r}: not in legacy_ids and not a "
            f"core category id of the prompt catalog {self.config_path}"
        )
