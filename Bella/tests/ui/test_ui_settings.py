import json

from ui_settings import LIMITS, UiSettings, load_settings, save_settings, settings_path


def test_roundtrip(tmp_path):
    p = tmp_path / "ui.json"
    s = UiSettings(size=300, opacity=0.5, always_on_top=False, hue_speed=0.2)
    assert save_settings(s, p)
    assert load_settings(p) == s


def test_missing_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "none.json") == UiSettings()


def test_corrupt_file_gives_defaults(tmp_path):
    p = tmp_path / "ui.json"
    p.write_text("{not json")
    assert load_settings(p) == UiSettings()
    p.write_text("[1,2,3]")
    assert load_settings(p) == UiSettings()


def test_values_are_clamped_and_unknown_keys_ignored(tmp_path):
    p = tmp_path / "ui.json"
    p.write_text(json.dumps({"size": 9999, "opacity": -3, "hue_speed": 7,
                             "bogus": 1, "always_on_top": 0}))
    s = load_settings(p)
    assert s.size == LIMITS["size"][1]
    assert s.opacity == LIMITS["opacity"][0]
    assert s.hue_speed == LIMITS["hue_speed"][1]
    assert s.always_on_top is False


def test_wrong_types_fall_back_per_field(tmp_path):
    p = tmp_path / "ui.json"
    p.write_text(json.dumps({"size": "big", "opacity": 0.6}))
    s = load_settings(p)
    assert s.size == UiSettings().size and s.opacity == 0.6


def test_save_failure_is_reported_not_raised(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert save_settings(UiSettings(), blocker / "sub" / "ui.json") is False


def test_path_resolution(monkeypatch, tmp_path):
    monkeypatch.delenv("BELLA_UI_SETTINGS", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert settings_path() == tmp_path / "bella" / "ui.json"
    monkeypatch.setenv("BELLA_UI_SETTINGS", str(tmp_path / "custom.json"))
    assert settings_path() == tmp_path / "custom.json"


def test_default_theme_is_stone_drops():
    assert UiSettings().theme == "stone_drops"


def test_theme_roundtrips_and_invalid_theme_resets(tmp_path):
    p = tmp_path / "ui.json"
    assert save_settings(UiSettings(theme="spectrum_pond"), p)
    assert load_settings(p).theme == "spectrum_pond"
    p.write_text(json.dumps({"theme": "does_not_exist"}))
    assert load_settings(p).theme == "stone_drops"
    p.write_text(json.dumps({"theme": 42}))
    assert load_settings(p).theme == "stone_drops"
    assert UiSettings(theme="nope").clamped().theme == "stone_drops"


def test_hue_coupling_clamped_and_roundtrips(tmp_path):
    assert UiSettings(hue_coupling=5.0).clamped().hue_coupling == 1.0
    assert UiSettings(hue_coupling=-1.0).clamped().hue_coupling == 0.0
    p = tmp_path / "ui.json"
    save_settings(UiSettings(hue_coupling=0.45), p)
    assert load_settings(p).hue_coupling == 0.45
    assert UiSettings().hue_coupling == 0.0     # off by default
