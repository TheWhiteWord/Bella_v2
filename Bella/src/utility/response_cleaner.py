"""Response cleaner utility for Bella voice assistant.

This module provides functions to clean LLM responses before they're sent to the TTS system,
removing system messages, tool call acknowledgments, and other text that shouldn't be spoken.

The mechanical part of the spoken-form policy lives here, not in the prompt
([R1] §12: the prompt is policy, code is enforcement; [R4]: each prompt
instruction costs compliance budget). The model is no longer told "no
formatting, emoji, URLs, symbols" — this cleaner STRIPS them: markdown
emphasis, links, headers, list markers, code ticks, emoji, and URLs never
reach the TTS or the conversation history (history stores the cleaned
text, so the model never reads its own formatting habits back either).
What cannot be stripped mechanically (lists still structured as
enumeration, numbers/dates written for the eye) stays a prompt
instruction: the plain_speech category.
"""

import re
from typing import Optional

# Emoji and other symbols that are noise when read aloud: everything in
# the symbol/emoji/pictograph ranges plus dingbats and variation
# selectors. Deliberately conservative: no letter/symbol math ranges
# that carry meaning (e.g. +, %, <) — TTS reads those fine and models
# use them in real content ("100%", "3+ years").
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"   # symbols, pictographs, emoji (incl. supplemental)
    "\U00002600-\U000027BF"   # misc symbols + dingbats
    "\U00002300-\U000023FF"   # misc technical (watch, hourglass, alarm)
    "\U0001F000-\U0001F0FF"   # playing cards etc.
    "\uFE0F"                  # variation selector (emoji decoration)
    "\u20E3"                  # combining enclosing keycap
    "\u200D"                  # zero-width joiner (glues emoji sequences)
    "]+"
)

# Bare URLs (http/https/www). Removed entirely: a spoken URL is noise.
_URL_RE = re.compile(r"(?:https?://|www\.)\S+")

# Markdown links [label](url): keep the label (it is content), drop the
# parenthesized target. Must run BEFORE _URL_RE (a bare url inside
# parens would otherwise be stripped and leave "()").
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(\s*[^)]*\s*\)")

# Markdown heading markers at line starts.
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)

# List markers at line starts: "- ", "* ", "+ ", "1. ", "1) ". The
# symbol is stripped (TTS would read it or stutter); the enumeration
# STRUCTURE remains the prompt's job (plain_speech), because turning a
# list into prose is not a mechanical operation.
_LIST_RE = re.compile(r"^\s{0,3}(?:[-*+]\s+|\d{1,3}[.)]\s+)", re.M)

def clean_response_for_tts(response: str) -> str:
    """Clean an LLM response to make it suitable for text-to-speech output.

    Strips, in order: markdown links (label kept), bare URLs, emoji,
    heading markers, list markers, emphasis/roleplay asterisks, code
    backticks — then collapses the whitespace the removals create.
    Plain conversational text passes through untouched.

    Args:
        response (str): Raw text from the LLM.

    Returns:
        str: The cleaned text, safe for TTS and for history.
    """
    if not response:
        return ""

    cleaned = response

    # Links before URLs: [label](url) -> label, so the bare-URL rule
    # never sees the target and no empty "()" survives.
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)

    # Unwrap emphasis instead of deleting it: the word inside the
    # asterisks is content ("you *should* like it" must not lose
    # "should"). Bold spans first, then single-word emphasis. What
    # still sits in asterisks after that is a multi-word roleplay
    # action (*smiles softly*) — deleted, not spoken, and never
    # across lines (a two-line span must not swallow a bullet that
    # happens to start with "*"). Stray markers and code backticks
    # go last.
    cleaned = re.sub(r'\*\*([^*]+)\*\*', r'\1', cleaned)
    cleaned = re.sub(r'\*(\S+)\*', r'\1', cleaned)
    cleaned = re.sub(r'\*[^*\n]+\*', '', cleaned)
    cleaned = re.sub(r'\*', '', cleaned)
    cleaned = re.sub(r'`', '', cleaned)

    # List markers last: by now every meaningful asterisk is resolved,
    # so what starts a line with "- ", "* ", "+ ", "1. " is a marker.
    cleaned = _LIST_RE.sub("", cleaned)

    # Clean up double spaces created by removals
    cleaned = re.sub(r'  +', ' ', cleaned)
    cleaned = re.sub(r'\n ', '\n', cleaned)

    return cleaned.strip()

# Keeping this for legacy compatibility if called elsewhere, but 
# stripped it from the main flow to prevent deleting valid text.
def extract_quoted_response(response: str) -> Optional[str]:
    """Extract text inside quotes if it appears to be the intended response.
    
    LLMs often use quotes to indicate the actual response vs. their thinking.
    
    Args:
        response: Raw text from LLM
        
    Returns:
        Quoted text if found, None otherwise
    """
    # Look for text in quotes (both single and double quotes)
    double_quotes = re.findall(r'"([^"]*)"', response)
    single_quotes = re.findall(r"'([^']*)'", response)
    
    all_quotes = double_quotes + single_quotes
    
    # If we found quoted text and it looks substantial enough
    if all_quotes and any(len(quote) > 10 for quote in all_quotes):
        # Join multiple quotes with spaces
        return " ".join(all_quotes)
    
    return None
