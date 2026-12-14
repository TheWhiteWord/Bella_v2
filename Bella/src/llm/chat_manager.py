"""Module for managing high-level chat interactions.

This module provides the main interface for chat interactions,
handling conversation context and model management.
"""

from .config_manager import PromptConfig
from .llama_client import generate
from ..inference import config as endpoint_config


async def generate_chat_response(
    user_input: str,
    history_context: str,
    model: str = None,
    timeout: float = 20.0
) -> str:
    """Generate a chat response via the chat endpoint.

    Args:
        user_input (str): User's input text
        history_context (str): Previous conversation history
        model (str, optional): Model to use for generation. If None, uses BELLA_CHAT_MODEL from config
        timeout (float): Maximum time to wait for response

    Returns:
        str: Generated response or error message
    """
    try:
        # Resolve model name if not specified
        if model is None:
            model = endpoint_config.chat_model()
        prompt_config = PromptConfig()
        system_prompt = prompt_config.get_system_prompt()
        print(f"Attempting to use model: {model}")  # Debug line
        response = await generate(
            prompt=f"Given this conversation history:\n{history_context}\n\nRespond to: {user_input}",
            model=model,
            system_prompt=system_prompt,
            verbose=True,
            timeout=timeout
        )

        if not response:
            return "I apologize, but I'm having trouble generating a response. Please make sure the inference endpoint is running."

        return response

    except Exception as e:
        print(f"Error in generate_chat_response: {str(e)}")
        return "An error occurred while generating the response."
