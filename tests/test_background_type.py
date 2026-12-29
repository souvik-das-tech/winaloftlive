"""BackgroundType: what may be typed, how the result is judged, and when it stops."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from winaloftlive.desktop import background_press as bp
from winaloftlive.desktop import background_type as bt
from winaloftlive.desktop import service
from winaloftlive.desktop.service import Desktop
from winaloftlive.uia.enums import ControlType, PropertyId


def test_line_breaks_become_one_kind():
    assert bt.clean_text("a\r\nb\rc") == "a\nb\nc"


@pytest.mark.parametrize("text", ["a\tb", "\x1b", "\x7f", "x" * (bt.MAX_TEXT + 1)])
def test_keys_and_endless_text_are_refused(text):
    with pytest.raises(ValueError):
        bt.clean_text(text)


def test_an_emoji_is_sent_as_two_codes():
    assert bt.utf16_units("aব😀") == [0x61, 0x09AC, 0xD83D, 0xDE00]


@pytest.mark.parametrize(
    "value,text,old,expected",
    [
        ("Feedback Form", "Feedback Form", "", True),
        ("Feedback  Form\n", "Feedback Form", "", True),
        ("Untitled form", "Feedback Form", "", False),
        ("eedback Form", "Feedback Form", "", False),
        ("old new", " new", "old", True),
        ("newold", "new", "old", False),
        ("TextText", "Text", "", True),  # Only the start is compared.
        ("Speed", "Speed\nDesign", "", True),  # Enter moved on to the next box.
        ("", "", "", True),
        ("left over", "", "", False),
    ],
)
def test_the_box_is_judged_by_what_it_holds(value, text, old, expected):
    assert bt.holds(value, text, old) is expected


def _finder(monkeypatch, *, page: bool) -> bt.TextFinder:
    finder = object.__new__(bt.TextFinder)
    finder.window = 7
    finder.brief_focus = False
    monkeypatch.setattr(bt, "is_page_window", lambda window: page)
    return finder


def _element(control_type=ControlType.EditControl, value=True, read_only=False):
    properties = {
        PropertyId.IsValuePatternAvailableProperty: value,
        PropertyId.ValueIsReadOnlyProperty: read_only,
    }
    return SimpleNamespace(
        CachedControlType=control_type,
        CachedNativeWindowHandle=0,
        GetCachedPropertyValue=lambda key: properties[key],
    )


def test_a_page_gets_keys_and_other_apps_a_value(monkeypatch):
    assert _finder(monkeypatch, page=True).action(_element()) == bt.PAGE
    assert _finder(monkeypatch, page=False).action(_element()) == bt.VALUE


@pytest.mark.parametrize(
    "element",
    [_element(ControlType.ButtonControl), _element(read_only=True), _element(value=False)],
)
def test_what_is_not_a_text_box_is_left_alone(monkeypatch, element):
    assert _finder(monkeypatch, page=True).action(element) is None


def test_another_window_of_the_same_app_is_not_pushed_aside(monkeypatch):
    monkeypatch.setattr(bt, "_in_the_way", lambda window: True)
    finder = _finder(monkeypatch, page=True)

    with pytest.raises(bp.PressError, match="brief_focus"):
        finder._stay_behind()


def test_typing_stops_when_the_user_comes_back(monkeypatch):
    monkeypatch.setattr(bt, "_in_the_way", lambda window: False)
    monkeypatch.setattr(bt.win32api, "GetLastInputInfo", lambda: 2)
    finder = _finder(monkeypatch, page=True)
    finder.brief_focus, finder.last_input = True, 1

    with pytest.raises(bp.PressError, match="came back"):
        finder._stay_behind(borrowed=True)


def test_the_reply_says_what_the_box_holds(monkeypatch):
    found = bp.Found("Name", "edit", (5, 6), bt.PAGE)
    press = Mock(return_value=bp.Outcome(found, state="'Ann'"))
    monkeypatch.setattr(service.background_press, "press", press)
    monkeypatch.setattr(service.background_press, "check_window", lambda handle: None)
    monkeypatch.setattr(service.background_press, "resolve_window", lambda title: 7)

    answer = object.__new__(Desktop).background_type("Ann", name="Name", window_name="Form")

    assert "'Name' at (5,6)" in answer and "now 'Ann'" in answer
    assert press.call_args.args[0] == bp.Target(7, name="Name")


def test_nothing_to_type_is_refused():
    with pytest.raises(ValueError, match="empty"):
        object.__new__(Desktop).background_type("", name="Name")
