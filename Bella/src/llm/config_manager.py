"""Module for managing prompt configurations.

Model selection is endpoint-driven: model ids come from the inference
endpoint's /v1/models listing via src/inference/config.py (.env). This module
only owns the assistant's prompt configuration.

prompts.yaml decomposes the persona into keyed UNITS plus an
ASSEMBLY layout; get_system_prompt() rebuilds the prompt from them.
The same unit ids are the evaluation harness's judgeable units
(evaluation/llm/behavioral_cases.yaml), so the app and the
evaluator share one source of truth. The assembled text is
byte-pinned by Bella/tests/test_prompt_config.py.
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

        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)

    def get_system_prompt(self) -> str:
        """Get the assistant's system prompt, assembled from units.

        Returns:
            str: The system prompt text
        """
        prompt = self.config['prompt']
        units = prompt['units']
        blocks = []
        for block in prompt['assembly']:
            if 'intro' in block:
                blocks.append('\n'.join(units[u] for u in block['intro']))
            else:
                group = block['group']
                lines = [group['title'] + ':']
                lines.extend('- ' + units[u] for u in group['bullets'])
                blocks.append('\n'.join(lines))
        return '\n\n'.join(blocks) + '\n'

    def get_unit(self, unit_id: str) -> str:
        """Get one persona unit's instruction text by id.

        The evaluation harness uses this to judge replies against
        the exact instruction the model actually received.

        Args:
            unit_id (str): A unit id from prompts.yaml.

        Returns:
            str: The unit's instruction text.
        """
        return self.config['prompt']['units'][unit_id]
