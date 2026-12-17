"""Response cleaner utility for Bella voice assistant.

This module provides functions to clean LLM responses before they're sent to the TTS system,
removing system messages, tool call acknowledgments, and other text that shouldn't be spoken.
"""

import re
from typing import Optional

def clean_response_for_tts(response: str) -> str:
    """Clean an LLM response to make it suitable for text-to-speech output.
    
    This simpler function focuses on removing roleplay asterisks (like *smiles*) 
    while preserving the raw text and supported paralinguistic tags like [laughter].
    """
    if not response:
        return ""
        
    cleaned = response
    
    # Unwrap emphasis instead of deleting it: the word inside the
    # asterisks is content ("you *should* like it" must not lose
    # "should"). Bold spans first, then single-word emphasis. What
    # still sits in asterisks after that is a multi-word roleplay
    # action (*smiles softly*) — deleted, not spoken. Stray markers
    # and code backticks go last.
    cleaned = re.sub(r'\*\*([^*]+)\*\*', r'\1', cleaned)
    cleaned = re.sub(r'\*(\S+)\*', r'\1', cleaned)
    cleaned = re.sub(r'\*[^*]+\*', '', cleaned)
    cleaned = re.sub(r'\*', '', cleaned)
    cleaned = re.sub(r'`', '', cleaned)
    
    # Clean up double spaces created by removals
    cleaned = re.sub(r'  +', ' ', cleaned)
    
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
