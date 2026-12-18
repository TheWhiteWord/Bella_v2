import pytest

from pending_changes import PendingChanges


def test_empty_by_default():
    p = PendingChanges()
    assert p.is_empty and p.describe() == "" and p.to_dict() == {}


def test_choice_is_recorded_and_maps_to_engine_names():
    p = (PendingChanges()
         .with_choice("chat_model", "m2", "m1")
         .with_choice("voice", "v2", "v1")
         .with_choice("persona", "Sage", "Bella"))
    assert p.to_dict() == {"BELLA_CHAT_MODEL": "m2", "BELLA_TTS_VOICE": "v2", "profile": "Sage"}
    assert p.describe() == "model → m2 · voice → v2 · persona → Sage"


def test_choosing_current_value_clears_only_that_kind():
    p = (PendingChanges().with_choice("chat_model", "m2", "m1")
         .with_choice("voice", "v2", "v1")
         .with_choice("chat_model", "m1", "m1"))
    assert p.chat_model is None and p.voice == "v2"


def test_blank_value_clears():
    assert PendingChanges().with_choice("voice", "", "v1").is_empty


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        PendingChanges().with_choice("size", "3", None)


def test_immutable():
    p = PendingChanges()
    p.with_choice("voice", "v2", "v1")
    assert p.is_empty
