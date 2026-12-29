"""What Gemini may call, and how its arguments become those of the tools."""

import asyncio
import json
import threading

import numpy as np
import pytest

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
