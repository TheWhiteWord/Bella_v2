"""Client for the chat completions endpoint (OpenAI compatible).

This module provides functions for generating text using the remote chat
endpoint configured in .env (see src/inference/config.py).
"""
import re
import logging
import asyncio
from typing import List

# Configure logging
logging.basicConfig(level=logging.INFO, 
                   format='[%(asctime)s] %(levelname)-8s %(message)s',
                   datefmt='%m/%d/%y %H:%M:%S')

from dotenv import load_dotenv
import pathlib
from openai import AsyncOpenAI, APIConnectionError

_PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[3]
_ENV_PATH = _PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=_ENV_PATH, override=True)

from src.inference import config as endpoint_config

API_KEY = "none" # Not used by local servers

def _default_model() -> str:
    """Resolve the configured default chat model id."""
    model = endpoint_config.chat_model()
    if not model:
        raise ValueError(
            "No chat model configured. Set BELLA_CHAT_MODEL in .env to one of "
            "the model ids exposed by the endpoint (GET /v1/models)."
        )
    return model

def _base_url() -> str:
    return endpoint_config.base_url("chat")

async def generate(
    prompt: str,
    model: str = None,
    system_prompt: str = "",
    verbose: bool = False,
    timeout: float = 60.0
) -> str:
    """Generate text using Llama.cpp server.
    
    Args:
        prompt: The prompt to send to the model
        model: The model name to use (must match a loaded model in router)
        system_prompt: System instructions for the model
        verbose: Whether to print debug information
        timeout: Maximum time to wait for response in seconds
        
    Returns:
        str: Generated text response
    """
    try:
        if not model:
            model = _default_model()
            
        if verbose:
            print(f"\nGenerating response with Llama.cpp")
            print(f"Model: {model}")

        # Note: thinking_mode logic (adding /think tags) is REMOVED 
        # because we now use distinct models for thinking vs normal.
        
        client = AsyncOpenAI(base_url=_base_url(), api_key=API_KEY)
        
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            # Optional thinking control: "none" turns the model's reasoning
            # off for low-latency voice replies (see endpoint config).
            extra = {}
            effort = endpoint_config.chat_effort()
            if effort:
                extra["extra_body"] = {"reasoning_effort": effort}
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0.7, # Default, can be tuned or passed
                    top_p=0.9,
                    max_tokens=None, # Let model decide
                    **extra,
                ),
                timeout=timeout
            )
        except APIConnectionError:
            return f"Error: chat endpoint {_base_url()} is not reachable. Is the inference server running?"
        
        content = response.choices[0].message.content

        if verbose:
            print(f"Response received from {model}")

        # Strip <think> tags if present in output (common in thinking models)
        content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
        
        return content

    except asyncio.TimeoutError:
        logging.error(f"Request timed out after {timeout} seconds")
        return "Error: Request timed out."
    except Exception as e:
        logging.error(f"Error generating response: {str(e)}")
        return f"Error generating response: {str(e)}"

async def list_available_models() -> List[str]:
    """List loaded models from Llama.cpp server."""
    try:
        client = AsyncOpenAI(base_url=_base_url(), api_key=API_KEY)
        models = await client.models.list()
        return [m.id for m in models.data]
    except Exception as e:
        logging.error(f"Error listing models: {str(e)}")
        return []
