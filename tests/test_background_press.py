"""BackgroundClick: which control is pressed, how, and when nothing may be."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from winaloftlive.desktop import background_press as bp
from winaloftlive.desktop import service
from winaloftlive.desktop.service import Desktop
from winaloftlive.toolkit import Toolbox
from winaloftlive.tools import background
from winaloftlive.tree.views import BoundingBox, TreeElementNode
from winaloftlive.uia.enums import ControlType


@pytest.mark.parametrize(
    "control_type,available,default,expected",
    [
        (ControlType.ButtonControl, {"invoke", "toggle"}, "", "invoke"),
        (ControlType.CheckBoxControl, {"invoke", "toggle"}, "", "toggle"),
        # Invoke would open a file where a click only selects it.
        (ControlType.ListItemControl, {"invoke", "select"}, "", "select"),
        (ControlType.ComboBoxControl, {"expand"}, "", "expand"),
        (ControlType.EditControl, {"invoke"}, "Press", None),
        (ControlType.GroupControl, {"expand"}, "", None),
        (ControlType.ButtonControl, set(), "Press", "default"),
        (ControlType.TextControl, set(), "Press", None),
    ],
)
def test_choose_action(control_type, available, default, expected):
    assert bp.choose_action(control_type, available, default) == expected


@pytest.mark.parametrize(
    "expected,actual,agree",
    [
        ("Save", "save", True),
        ("Save", "Save file", True),
        ("Save", "", True),
        ("Save", "Delete", False),
    ],
)
def test_names_agree(expected, actual, agree):
    assert bp.names_agree(expected, actual) is agree


def _fake_work(monkeypatch, press):
    """Replace the COM part; keep the hand-over between the two threads."""

    def work(job):
        job.found = bp.Found("Save", "button", (5, 5), "invoke")
        job.located.set()
        job.go.wait()
        if job.cancelled:
            return
        with job.lock:
            if job.cancelled:
                return
            job.handed_over = True
        press()

    monkeypatch.setattr(bp._Press, "_work", work)
    monkeypatch.setattr(bp, "ANSWER_SECONDS", 0.05)


def test_nothing_is_pressed_when_the_last_check_fails(monkeypatch):
    press = Mock()
    _fake_work(monkeypatch, press)

    with pytest.raises(ValueError, match="taken over"):
        bp.press(bp.Target(1), Mock(side_effect=ValueError("taken over")))

    press.assert_not_called()


def test_an_app_that_does_not_answer_is_reported_and_not_waited_for(monkeypatch):
    release = threading.Event()
    _fake_work(monkeypatch, release.wait)
    try:
        assert bp.press(bp.Target(1)).answered is False
    finally:
        release.set()


def test_a_failure_after_the_press_does_not_claim_nothing_happened(monkeypatch):
    _fake_work(monkeypatch, Mock(side_effect=bp.PressError("broken")))

    with pytest.raises(bp.PressError, match="Check the screen") as error:
        bp.press(bp.Target(1))
    assert "Nothing was pressed" not in str(error.value)


def _desktop(handle: int | None = 7) -> Desktop:
    box = BoundingBox(left=0, top=0, right=20, bottom=10, width=20, height=10)
    node = TreeElementNode(
        name="Save", control_type="Button", bounding_box=box, center=box.get_center()
    )
    node.window_handle = handle
    desktop = object.__new__(Desktop)
    desktop.desktop_state = SimpleNamespace(tree_state=SimpleNamespace(interactive_nodes=[node]))
    return desktop


def test_a_label_names_its_window_place_and_control():
    assert _desktop()._background_target(0) == bp.Target(7, point=(10, 5), name="Save")


@pytest.mark.parametrize("label,handle", [(1, 7), (-1, 7), (0, None)])
def test_a_label_without_a_target_is_refused(label, handle):
    with pytest.raises(ValueError):
        _desktop(handle)._background_target(label)


def test_click_shows_the_pointer_before_it_presses(monkeypatch):
    events = []
    monkeypatch.setattr(service.background_press, "check_window", lambda handle: None)
    monkeypatch.setattr(service.pointer_overlay, "clear_numbers", lambda: False)
    monkeypatch.setattr(
        service.pointer_overlay, "point_at", lambda x, y: events.append(("point", x, y)) or 0
    )
    monkeypatch.setattr(service.pointer_overlay, "tap", lambda: events.append("tap"))

    def press(target, before, **how):
        found = bp.Found("Save", "button", target.point, "toggle")
        before(found)
        events.append("press")
        return bp.Outcome(found, state="on")

    monkeypatch.setattr(service.background_press, "press", press)

    answer = _desktop().background_click(label=0)

    assert events == [("point", 10, 5), "tap", "press"]
    assert "Pressed button 'Save' at (10,5)" in answer
    assert "It is now on." in answer


@pytest.mark.parametrize("arguments", [{}, {"label": 1, "name": "Save"}, {"loc": [1, 2, 3]}])
async def test_the_tool_wants_exactly_one_target(arguments):
    desktop = Mock()
    toolbox = Toolbox()
    background.register(toolbox, get_desktop=lambda: desktop)

    with pytest.raises(ValueError):
        await toolbox.tools["BackgroundClick"].call(arguments)
    desktop.background_click.assert_not_called()
