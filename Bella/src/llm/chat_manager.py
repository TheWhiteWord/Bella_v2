"""Module for managing high-level chat interactions.

This module provides the main interface for chat interactions,
handling conversation context and model management.
"""

from typing import List

from .config_manager import PromptConfig
from .llama_client import generate, generate_stream
from ..inference import config as endpoint_config


def history_messages(history: List[str]) -> List[dict]:
    """Alternating history entries as role-labeled chat turns.

    The conversation history is a flat list where even indices are the
    user's turns and odd indices are Bella's — the format the model
    was trained on, delivered as real chat messages instead of an
    unlabeled transcript blob. Empty assistant entries (an interrupt
    before first audio) are passed through unchanged to keep the
    alternation intact.
    """
    return [
        {"role": "user" if i % 2 == 0 else "assistant", "content": entry}
        for i, entry in enumerate(history or [])
    ]


async def stream_chat_response(
    user_input: str,
    history: List[str] = None,
    model: str = None,
    timeout: float = 20.0,
    profile=None,
):
    """Stream a chat response as clean text deltas.

    Thin streaming twin of generate_chat_response(): same request
    construction (role-labeled history turns + system prompt), but
    yields the visible deltas as they arrive via generate_stream.

    Errors pass through unconverted — unlike the non-streaming sibling,
    which returns friendly strings. The streaming consumer must
    distinguish a clean end from a failed stream (spec edge cases).

    Args:
        user_input (str): User's input text
        history (List[str], optional): Alternating conversation history
            (even index = user turn, odd = Bella's reply)
        model (str, optional): Model to use for generation. If None, uses BELLA_CHAT_MODEL from config
        timeout (float): Maximum time to wait for the stream

    Yields:
        str: Clean visible text deltas
    """
    if model is None:
        model = endpoint_config.chat_model()
    prompt_config = PromptConfig(profile=profile)
    system_prompt = prompt_config.get_system_prompt()
    async for delta in generate_stream(
        prompt=user_input,
        model=model,
        system_prompt=system_prompt,
        timeout=timeout,
        history_messages=history_messages(history),
    ):
        yield delta


async def generate_chat_response(
    user_input: str,
    history: List[str] = None,
    model: str = None,
    timeout: float = 20.0,
    profile=None,
) -> str:
    """Generate a chat response via the chat endpoint.

    Args:
        user_input (str): User's input text
        history (List[str], optional): Alternating conversation history
            (even index = user turn, odd = Bella's reply)
        model (str, optional): Model to use for generation. If None, uses BELLA_CHAT_MODEL from config
        timeout (float): Maximum time to wait for response

    Returns:
        str: Generated response or error message
    """
    try:
        # Resolve model name if not specified
        if model is None:
            model = endpoint_config.chat_model()
        prompt_config = PromptConfig(profile=profile)
        system_prompt = prompt_config.get_system_prompt()
        print(f"Attempting to use model: {model}")  # Debug line
        response = await generate(
            prompt=user_input,
            model=model,
            system_prompt=system_prompt,
            verbose=True,
            timeout=timeout,
            history_messages=history_messages(history),
        )

        if not response:
            return "I apologize, but I'm having trouble generating a response. Please make sure the inference endpoint is running."

        return response

    except Exception as e:
        print(f"Error in generate_chat_response: {str(e)}")
        return "An error occurred while generating the response."
