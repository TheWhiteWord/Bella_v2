"""Client for the chat completions endpoint (OpenAI compatible).

This module provides functions for generating text using the remote chat
endpoint configured in .env (see src/inference/config.py).
"""
import re
import logging
import asyncio
from typing import List, AsyncGenerator

# Configure logging
logging.basicConfig(level=logging.INFO, 
                   format='[%(asctime)s] %(levelname)-8s %(message)s',
                   datefmt='%m/%d/%y %H:%M:%S')

from dotenv import load_dotenv
import pathlib
from openai import AsyncOpenAI, APIConnectionError

_PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
_ENV_PATH = _PROJECT_ROOT / ".env"
# Same .env file src/inference/config.py loads (the package root's
# .env, not the repo root's). ONE file, ONE load: with two load points
# both overriding, which file won depended on import order — a silent
# config divergence (verified live: effort from one, budget from the
# other in the same process).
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


_THINK_OPEN = "<think"
_THINK_CLOSE = "</think"


class ThinkStripFilter:
    """Incremental filter removing thinking blocks from a token stream.

    Stateful companion to the batch think-strip in generate(): models emit
    reasoning wrapped in <think>...</think` and the tags can straddle any
    delta boundary, so each delta passes through feed() and only fully
    visible text comes back out. Everything inside a block is swallowed;
    a trailing partial tag is held back until the next delta decides.
    """

    def __init__(self) -> None:
        self._inside = False
        self._expect_gt = False
        self._buffer = ""

    def feed(self, delta: str) -> str:
        """Add a delta, return the clean text it makes visible."""
        self._buffer += delta
        out = []
        while True:
            if self._inside:
                idx = self._buffer.find(_THINK_CLOSE)
                if idx >= 0:
                    end = idx + len(_THINK_CLOSE)
                    if end < len(self._buffer):
                        if self._buffer[end] == ">":
                            end += 1
                        self._buffer = self._buffer[end:]
                    else:
                        # The closing '>' may arrive in the next delta.
                        self._buffer = ""
                        self._expect_gt = True
                    self._inside = False
                    continue
                keep = _partial_tag_suffix_len(self._buffer, _THINK_CLOSE)
                self._buffer = self._buffer[len(self._buffer) - keep :] if keep else ""
                break
            if self._expect_gt:
                if not self._buffer:
                    break  # wait for the next delta to decide
                if self._buffer[0] == ">":
                    self._buffer = self._buffer[1:]
                self._expect_gt = False
                continue
            idx = self._buffer.find(_THINK_OPEN)
            if idx >= 0:
                out.append(self._buffer[:idx])
                self._buffer = self._buffer[idx + len(_THINK_OPEN) :]
                self._inside = True
                continue
            keep = _partial_tag_suffix_len(self._buffer, _THINK_OPEN)
            emit = self._buffer[: len(self._buffer) - keep]
            self._buffer = self._buffer[len(self._buffer) - keep :] if keep else ""
            if emit:
                out.append(emit)
            break
        return "".join(out)

    def flush(self) -> str:
        """Reset at stream end. Returns "" by construction.

        Outside a thinking block the only held-back text is a partial
        tag prefix (discarded — at most a few characters of garbage);
        inside one, the remaining reasoning is discarded and never
        spoken.
        """
        self._buffer = ""
        self._inside = False
        self._expect_gt = False
        return ""


def _partial_tag_suffix_len(buffer: str, tag: str) -> int:
    """Longest k such that buffer[-k:] is a proper prefix of tag."""
    for k in range(min(len(tag) - 1, len(buffer)), 0, -1):
        if buffer[-k:] == tag[:k]:
            return k
    return 0


def _chat_sampling() -> tuple:
    """(extra_body sampling dict, thinking_on flag) for a chat request.

    Two knobs, resolved together:
      - reasoning_effort: "none" (default) turns thinking OFF for
        low-latency voice replies.
      - reasoning_budget_tokens: when thinking is ON
        (BELLA_CHAT_EFFORT unset/""/"on"/"auto") and
        BELLA_CHAT_REASONING_BUDGET is set, caps the model's reasoning
        at that many tokens — llama.cpp then forces the thinking
        end-tag, keeping time-to-first-word bounded.

    Sampling follows Qwen3's two documented rows: thinking mode wants
    temperature 0.6 / top_p 0.95, non-thinking 0.7 / 0.8 (top_k 20,
    min_p 0, repeat penalty 1 in both). top_k/min_p/repeat_penalty are
    llama.cpp extensions and travel via extra_body.
    """
    sampling = {"top_k": 20, "min_p": 0.0, "repeat_penalty": 1.0}
    effort = endpoint_config.chat_effort()
    thinking_on = effort is None
    if effort:
        sampling["reasoning_effort"] = effort
    if thinking_on:
        budget = endpoint_config.chat_reasoning_budget()
        if budget is not None:
            sampling["reasoning_budget_tokens"] = budget
    return sampling, thinking_on


async def generate_stream(
    prompt: str,
    model: str = None,
    system_prompt: str = "",
    verbose: bool = False,
    timeout: float = 60.0,
    history_messages: List[dict] = None
) -> AsyncGenerator[str, None]:
    """Stream visible text deltas from the chat endpoint.

    Same request construction as generate() but with stream=True,
    yielding text deltas as they arrive. Thinking blocks are stripped
    incrementally (ThinkStripFilter) so reasoning never reaches the
    caller, even when the tags straddle delta boundaries.

    Error contract (deliberately different from generate()): errors
    are NOT converted to friendly strings — a failed stream raises
    (after any deltas already yielded), letting the caller speak what
    arrived and mark the turn incomplete. The HTTP stream is closed on
    normal end, error, and cancellation.

    Args:
        prompt: The prompt to send to the model
        model: The model name to use (must match a loaded model in router)
        system_prompt: System instructions for the model
        verbose: Whether to print debug information
        timeout: Maximum time to wait for the whole stream in seconds
        history_messages: Prior conversation turns as role-labeled chat
            messages, inserted between the system prompt and the prompt

    Yields:
        str: Clean visible text deltas
    """
    if not model:
        model = _default_model()

    if verbose:
        print(f"\nStreaming response with Llama.cpp")
        print(f"Model: {model}")

    client = AsyncOpenAI(base_url=_base_url(), api_key=API_KEY)

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages += history_messages or []
    messages.append({"role": "user", "content": prompt})

    # Optional thinking control + budget: "none" turns the model's
    # reasoning off for low-latency voice replies; with thinking on,
    # BELLA_CHAT_REASONING_BUDGET caps the think (see _chat_sampling).
    sampling, thinking_on = _chat_sampling()
    extra = {"extra_body": sampling}
    temperature, top_p = (0.6, 0.95) if thinking_on else (0.7, 0.8)

    think_filter = ThinkStripFilter()
    stream = None
    try:
        stream = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            top_p=top_p,
            max_tokens=None,
            stream=True,
            **extra,
        )
        async with asyncio.timeout(timeout):
            async for chunk in stream:
                if not chunk.choices:
                    continue
                content = getattr(chunk.choices[0].delta, "content", None)
                if not content:
                    continue
                clean = think_filter.feed(content)
                if clean:
                    yield clean
        think_filter.flush()
    finally:
        if stream is not None:
            await stream.close()
        # Close the per-call client so its keep-alive connections do not
        # outlive the stream.
        await client.close()

async def generate(
    prompt: str,
    model: str = None,
    system_prompt: str = "",
    verbose: bool = False,
    timeout: float = 60.0,
    history_messages: List[dict] = None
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
        messages += history_messages or []
        messages.append({"role": "user", "content": prompt})

        try:
            # Optional thinking control + budget: same construction as
            # generate_stream() (see _chat_sampling).
            sampling, thinking_on = _chat_sampling()
            extra = {"extra_body": sampling}
            temperature, top_p = (0.6, 0.95) if thinking_on else (0.7, 0.8)
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    top_p=top_p,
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
