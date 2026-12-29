"""What Gemini may call, and how its arguments become those of the tools."""

import asyncio
import json
import threading

import numpy as np
import pytest

from winaloftlive.desktop.background_press import NotAsked, PressError
from winaloftlive.live.actions import SHAPES, Actions, declarations
from winaloftlive.live.gate import Question, question_for
from winaloftlive.live.screen import Frame
from winaloftlive.tools import build_toolbox

FRAME = Frame(b"", (100, 50, 2020, 1130), np.zeros((54, 96), dtype=np.float32))


class FakeDesktop:
    desktop_state = object()

    def __init__(self):
        self.clicked = []

    def get_coordinates_from_label(self, label):
        return (label, label + 1)

    def quiet_click(self, loc, double=False):
        raise PressError("Only the mouse can do that.")

    def click(self, loc, button, clicks):
        self.clicked.append((loc, button, clicks))
        return ""


def make(allow=True):
    desktop = FakeDesktop()
    asked: list[Question] = []

    async def ask(question):
        asked.append(question)
        return "allow" if allow else "deny"

    toolbox = build_toolbox(lambda: desktop)
    return Actions(toolbox, desktop, ask=ask, ask_before=lambda: "risky"), desktop, asked


def run(actions, name, args):
    return asyncio.run(actions.run(name, args, FRAME, threading.Event()))


def test_grid_covers_the_display_that_was_filmed():
    assert FRAME.to_pixels(0, 0) == [100, 50]
    assert FRAME.to_pixels(500, 500) == [1060, 590]
    assert FRAME.to_pixels(1000, 1000) == [2019, 1129]


@pytest.mark.parametrize("point", [(-1, 5), (5, 1001), (float("nan"), 5)])
def test_positions_off_the_grid_are_refused(point):
    with pytest.raises(ValueError):
        FRAME.to_pixels(*point)


def test_declarations_show_x_and_y_and_plain_types():
    tools = {item["name"]: item for item in declarations(build_toolbox(lambda: None))}
    assert tools.keys() == SHAPES.keys()
    click = tools["Click"]["parametersJsonSchema"]["properties"]
    assert "loc" not in click
    assert click["x"]["type"] == click["y"]["type"] == "integer"
    assert tools["Type"]["parametersJsonSchema"]["required"] == ["text"]
    text = json.dumps(list(tools.values()))
    assert "anyOf" not in text and '"null"' not in text


def test_click_lands_on_the_pixel_and_on_the_label():
    actions, desktop, _ = make()
    assert run(actions, "Click", {"x": 500, "y": 500}).startswith("Single left clicked")
    run(actions, "Click", {"label": 7})
    assert [loc for loc, *_ in desktop.clicked] == [[1060, 590], [7, 8]]


@pytest.mark.parametrize(
    "args", [{"x": 5}, {"loc": [1, 2]}, {"x": 5, "y": 5000}, {"x": 1, "y": 1, "button": "up"}]
)
def test_wrong_arguments_click_nothing(args):
    actions, desktop, _ = make()
    assert run(actions, "Click", args).startswith("Error")
    assert desktop.clicked == []


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("PowerShell", {"command": "dir"}),
        ("FileSystem", {"mode": "delete", "path": "a"}),
        ("FileSystem", {"mode": "recycle", "path": "a"}),
        ("FileSystem", {"mode": "write", "path": "a", "content": "b"}),
        ("FileSystem", {"mode": "move", "path": "a", "destination": "b"}),
        ("Registry", {"mode": "set", "path": "HKCU:\\x", "name": "n", "value": "v"}),
        ("Process", {"mode": "kill", "pid": 1}),
        ("App", {"mode": "launch_executable", "executable": "C:\\a.exe"}),
        ("Workflow", {"mode": "delete", "name": "a"}),
    ],
)
def test_risky_calls_need_an_answer(name, args):
    assert question_for(name, args)
    actions, _, asked = make(allow=False)
    assert run(actions, name, args).startswith("Not done")
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("Click", {"loc": [1, 1]}),
        ("App", {"name": "Notepad"}),
        ("FileSystem", {"mode": "list", "path": "a"}),
        ("Process", {"mode": "list"}),
        ("PowerShell", {"job_id": "1"}),
    ],
)
def test_harmless_calls_do_not_ask(name, args):
    assert question_for(name, args) is None


class SendDesktop(FakeDesktop):
    def describe_target(self, **_):
        return {"name": "Send", "control_type": "ButtonControl", "process": "app.exe", "title": "Mail"}


def sender():
    desktop = SendDesktop()
    asked: list[Question] = []

    async def ask(question):
        asked.append(question)
        return "allow"

    actions = Actions(build_toolbox(lambda: desktop), desktop, ask=ask, ask_before=lambda: "risky")
    return actions, desktop, asked


def test_send_is_not_pressed_twice_for_one_request():
    actions, desktop, asked = sender()
    request = threading.Event()
    press = {"x": 500, "y": 500}

    async def both():
        first = await actions.run("Click", press, FRAME, request)
        return first, await actions.run("Click", press, FRAME, request)

    first, second = asyncio.run(both())
    assert not first.startswith("Not done")
    assert second.startswith("Not done")
    assert len(desktop.clicked) == len(asked) == 1
    run(actions, "Click", press)  # A new request may.
    assert len(desktop.clicked) == 2


def test_copy_screen_needs_both_corners_or_the_whole_screen():
    actions, _, _ = make()
    assert run(actions, "CopyScreen", {"x": 1, "y": 1}).startswith("Error")


def test_there_is_no_screen_recording():
    assert "RecordScreen" not in SHAPES


def test_a_click_leaves_the_mouse_alone_where_it_can():
    actions, desktop, _ = make()
    quiet = []
    desktop.quiet_click = lambda loc, double: quiet.append((loc, double)) or "Clicked."
    assert run(actions, "Click", {"x": 500, "y": 500}) == "Clicked."
    assert run(actions, "Click", {"label": 7, "clicks": 2}) == "Clicked."
    assert quiet == [((1060, 590), False), ((7, 8), True)]
    assert desktop.clicked == []
    run(actions, "Click", {"x": 500, "y": 500, "button": "right"})
    assert [button for _, button, _ in desktop.clicked] == ["right"]


def test_the_mouse_does_not_repeat_what_the_app_was_asked_to_do():
    actions, desktop, _ = make()

    def broken(loc, double):
        error = PressError("Check the screen.")
        error.touched = True
        raise error

    desktop.quiet_click = broken
    assert "Check the screen" in run(actions, "Click", {"x": 1, "y": 1})
    assert desktop.clicked == []


def test_something_risky_found_while_clicking_is_asked_about():
    actions, desktop, asked = make(allow=False)

    def risky(loc, double):
        raise NotAsked("Send")

    desktop.quiet_click = risky
    desktop.describe_target = lambda background=False, **_: {
        "name": "Send" if background else "",
        "control_type": "button",
        "title": "Mail",
        "process": "mail.exe",
    }
    assert run(actions, "Click", {"x": 1, "y": 1}).startswith("Not done")
    assert [question.target for question in asked] == ["Send"]
    assert desktop.clicked == []


def test_typing_and_scrolling_use_the_own_pointer_too():
    actions, desktop, _ = make()
    calls = []
    desktop.quiet_type = lambda *args: calls.append(args) or "Typed."
    desktop.quiet_scroll = lambda *args: calls.append(args) or "Scrolled."
    run(actions, "Type", {"x": 0, "y": 0, "text": "hi", "press_enter": True})
    run(actions, "Scroll", {"x": 0, "y": 0, "direction": "up", "wheel_times": 3})
    assert calls == [((100, 50), "hi", False, True), ((100, 50), False, -3)]


@pytest.mark.parametrize(("now", "moved"), [((300, 301), True), ((900, 20), False)])
def test_the_mouse_goes_back_unless_the_user_moved_it(monkeypatch, now, moved):
    placed = []
    monkeypatch.setattr("winaloftlive.live.actions.win32api.GetCursorPos", lambda: now)
    monkeypatch.setattr("winaloftlive.live.actions.win32api.SetCursorPos", placed.append)
    asyncio.run(Actions._return_mouse((5, 6), [300, 300]))
    assert placed == ([(5, 6)] if moved else [])
