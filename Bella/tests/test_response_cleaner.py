"""Unit tests for clean_response_for_tts emphasis/roleplay handling."""
from src.utility.response_cleaner import clean_response_for_tts


def test_emphasis_is_unwrapped_not_deleted():
    # drive-3 regression: "you *should* like it" lost the word "should"
    assert clean_response_for_tts("you *should* like it") == "you should like it"


def test_bold_is_unwrapped():
    assert clean_response_for_tts("a **bold** claim") == "a bold claim"


def test_roleplay_action_is_deleted():
    assert clean_response_for_tts("*smiles softly* Hello there.") == "Hello there."


def test_stray_asterisks_removed():
    assert clean_response_for_tts("no * stray stars") == "no stray stars"


def test_code_ticks_removed():
    assert clean_response_for_tts("run `make dev` now") == "run make dev now"


def test_plain_text_untouched():
    text = "I'm doing better than I should be, honestly."
    assert clean_response_for_tts(text) == text
