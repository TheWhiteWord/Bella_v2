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


# -- mechanical spoken-form enforcement ([R1] §12: code, not prompt) ---

def test_bare_url_is_removed():
    assert clean_response_for_tts(
        "check https://example.com/very/long/path for details"
    ) == "check for details"

def test_www_url_is_removed():
    assert clean_response_for_tts("see www.example.com now") == "see now"

def test_markdown_link_keeps_label_drops_target():
    assert clean_response_for_tts(
        "read [the docs](https://docs.example.com) first"
    ) == "read the docs first"

def test_emoji_are_removed():
    assert clean_response_for_tts("great job! 🎉🎉 that's wild \U0001F600") \
        == "great job! that's wild"

def test_keycap_and_zwj_sequences_removed():
    # variation selector + zero-width joiner sequences go with the emoji
    assert clean_response_for_tts("pick \u23F0\uFE0F or skip") == "pick or skip"

def test_heading_markers_removed():
    assert clean_response_for_tts("## A Big Point\nand more") == "A Big Point\nand more"

def test_bullet_markers_removed():
    assert clean_response_for_tts("- first thing\n- second thing") \
        == "first thing\nsecond thing"

def test_numbered_markers_removed():
    assert clean_response_for_tts("1. wake up\n2. coffee") == "wake up\ncoffee"

def test_asterisk_bullets_survive_as_text():
    # "*" line-starts are eaten by stray-marker removal before the list
    # rule; the words remain, never the symbols
    assert clean_response_for_tts("* first\n* second") \
        == "first\nsecond"

def test_roleplay_action_at_line_start_still_deleted():
    assert clean_response_for_tts("*smiles softly* Hello there.") == "Hello there."

def test_multiline_roleplay_span_does_not_eat_bullets():
    # pre-existing hazard fixed: a two-asterisk span must not cross lines
    # and swallow whatever sits between it and the next asterisk. The
    # safe failure mode: the action's WORDS are kept (asterisks gone),
    # and the bullet line survives untouched.
    text = "*winks and\nleans in* nonsense\n- real point"
    cleaned = clean_response_for_tts(text)
    assert "*" not in cleaned
    assert "real point" in cleaned
    assert "leans in" in cleaned  # kept, not swallowed

def test_meaningful_symbols_survive():
    # +, %, < carry meaning; TTS reads them fine and models use them
    text = "that's 100% a win, 3+ years in the making, less < 5 minutes"
    assert clean_response_for_tts(text) == text
