"""What the app's own pointer may press, and what it leaves to the mouse."""

from types import SimpleNamespace

import pytest

from winaloftlive.desktop import background_press as bp
from winaloftlive.desktop import quiet
from winaloftlive.uia.enums import ControlType, PropertyId


def element(control_type, height=30, children=(), **on):
    have = {int(getattr(PropertyId, name)) for name in on}
    return SimpleNamespace(
        CachedControlType=control_type,
        CachedName="",
        CachedIsOffscreen=False,
        CachedBoundingRectangle=SimpleNamespace(left=0, top=0, right=200, bottom=height),
        GetCachedPropertyValue=lambda key: True if key in have else None,
        children=children,
    )


INVOKE = {"IsInvokePatternAvailableProperty": True}


def finder(kind, monkeypatch, front=True):
    made = object.__new__(kind)
    made.window = 7
    monkeypatch.setattr(quiet, "_in_front", lambda window: front)
    made._check_time = lambda: None
    made._children = lambda parent: parent.children
    made._outside_parent = lambda x, y, name: None
    return made


def test_a_video_or_card_is_not_a_button(monkeypatch):
    click = finder(quiet.ClickFinder, monkeypatch)
    assert click.action(element(ControlType.GroupControl, 30, **INVOKE))
    assert click.action(element(ControlType.GroupControl, 400, **INVOKE)) is None


def test_a_slider_in_a_button_is_left_to_the_mouse(monkeypatch):
    click = finder(quiet.ClickFinder, monkeypatch)
    slider = element(ControlType.SliderControl)
    click.root = element(
        ControlType.WindowControl,
        children=[element(ControlType.GroupControl, 60, [slider], **INVOKE)],
    )
    with pytest.raises(bp.PressError) as error:
        click.at_point(5, 5, "")
    assert not error.value.touched


def test_a_text_box_takes_the_cursor_only_in_the_window_in_front(monkeypatch):
    box = element(ControlType.EditControl)
    assert finder(quiet.ClickFinder, monkeypatch).action(box) == quiet._FOCUS
    assert finder(quiet.ClickFinder, monkeypatch, front=False).action(box) is None


def test_a_double_click_opens_items_only(monkeypatch):
    opens = finder(quiet.OpenFinder, monkeypatch)
    assert opens.action(element(ControlType.ListItemControl, **INVOKE)) == bp._INVOKE
    assert opens.action(element(ControlType.ButtonControl, **INVOKE)) is None


@pytest.mark.parametrize(("error", "touched"), [(bp.NotStarted, False), (bp.PressError, True)])
def test_a_failure_tells_whether_the_app_was_asked(monkeypatch, error, touched):
    current = element(ControlType.ButtonControl)
    current.CachedIsEnabled = True
    current.CachedLocalizedControlType = "button"
    current.BuildUpdatedCache = lambda cache: current

    def fail(*_):
        raise error("broken")

    fake = SimpleNamespace(
        cache=None, at_point=lambda *_: current, action=lambda _: "invoke", press=fail
    )
    with pytest.raises(bp.PressError) as raised:
        bp.press(bp.Target(7, point=(1, 2)), open_window=lambda *_: fake)
    assert raised.value.touched is touched
