"""Module for managing prompt configurations.

Model selection is endpoint-driven: model ids come from the inference
endpoint's /v1/models listing via src/inference/config.py (.env). This module
only owns the assistant's prompt configuration.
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

    def get_system_prompt(self, prompt_type: str = "system_long") -> str:
        """Get system prompt by type.

        Args:
            prompt_type (str, optional): Type of prompt to retrieve ('system_long' or 'system').
                Defaults to 'system_long'.

        Returns:
            str: The system prompt text
        """
        return self.config['prompt'].get(prompt_type, self.config['prompt']['system_long'])
