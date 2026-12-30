"""Settings and the global shortcut."""

import pytest

from winaloftlive.live.settings import Settings
from winaloftlive.ui.window import parse_hotkey


def test_settings_survive_a_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    Settings(voice_replies=True, bar_x=5, bar_y=6).save(path)
    assert Settings.load(path) == Settings(voice_replies=True, bar_x=5, bar_y=6)


@pytest.mark.parametrize("text", ["", "[]", '{"voice_replies": "yes", "bar_x": true}'])
def test_broken_settings_fall_back_to_the_defaults(tmp_path, text):
    path = tmp_path / "settings.json"
    path.write_text(text, encoding="utf-8")
    assert Settings.load(path) == Settings()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"ask_before_risky": false}', "never"),
        ('{"ask_before_risky": true}', "risky"),
        ('{"ask_before": "always", "ask_before_risky": false}', "always"),
        ('{"ask_before": "off"}', "risky"),
    ],
)
def test_when_to_ask(tmp_path, text, expected):
    path = tmp_path / "settings.json"
    path.write_text(text, encoding="utf-8")
    assert Settings.load(path).ask_before == expected


def test_hotkeys():
    assert parse_hotkey("Ctrl+Alt+Space") == (3, 0x20)
    assert parse_hotkey("ctrl+shift+f5") == (6, 0x74)
    assert parse_hotkey("Space") is None
    assert parse_hotkey("Ctrl+Nope") is None


def test_unknown_places_and_long_instructions(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"show_in": "moon", "instructions": "%s"}' % ("x" * 3000), encoding="utf-8")
    settings = Settings.load(path)
    assert settings.show_in == "tray" and len(settings.instructions) == 2000
