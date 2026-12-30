"""What Gemini may call, and how its arguments become those of the tools."""

import asyncio
import json
import threading

import numpy as np
import pytest

from winaloftlive.desktop.background_press import NotAsked, PressError
from winaloftlive.live import local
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


def run(actions, name, args, risk="safe"):
    args = {**args, "risk": risk}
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
    assert tools["Type"]["parametersJsonSchema"]["required"] == ["text", "risk"]
    assert all("risk" in tool["parametersJsonSchema"]["required"] for tool in tools.values())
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
    press = {"x": 500, "y": 500, "risk": "safe"}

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


@pytest.mark.parametrize("args", [{}, {"risk": None}, {"risk": "harmless"}])
def test_a_step_without_a_known_risk_does_not_run(args):
    actions, desktop, _ = make()
    call = actions.run("Click", {"x": 1, "y": 1, **args}, FRAME, threading.Event())
    assert "pay, send, delete" in asyncio.run(call)
    assert desktop.clicked == []


@pytest.mark.parametrize(
    ("risk", "voice"), [("pay", False), ("delete", False), ("command", False), ("send", True)]
)
def test_a_declared_risk_asks_even_if_the_button_has_no_telling_name(risk, voice):
    actions, desktop, asked = make(allow=False)
    assert run(actions, "Click", {"x": 1, "y": 1}, risk).startswith("Not done")
    assert [(question.effect, question.voice) for question in asked] == [(risk, voice)]
    assert desktop.clicked == []


def test_calling_a_send_button_safe_still_asks():
    actions, _, asked = sender()
    run(actions, "Click", {"x": 1, "y": 1}, "safe")
    assert [question.effect for question in asked] == ["send"]


def test_the_stricter_of_name_and_declared_risk_counts():
    actions, _, asked = sender()
    run(actions, "Click", {"x": 1, "y": 1}, "pay")
    assert [(question.effect, question.voice) for question in asked] == [("pay", False)]


def test_looking_never_asks_whatever_it_is_called():
    actions, desktop, asked = make()
    desktop.quiet_scroll = lambda *_: "Scrolled."
    assert run(actions, "Scroll", {"x": 1, "y": 1}, "delete") == "Scrolled."
    assert asked == []


def picture(handle=1, place=0):
    gray = np.full((540, 960), 200, dtype=np.uint8)
    gray[260:280:4, 470:490] = place
    return Frame(b"", (0, 0, 1920, 1080), np.zeros((54, 96), dtype=np.float32), gray,
                 ((handle, (0, 0, 1920, 1080)),))


def click_on(seen, *later, times=1, allow=True, risk="safe", args=None):
    actions, desktop, asked = make(allow)
    shots = iter(later)
    actions._grab = lambda: next(shots)
    request = threading.Event()

    async def clicks():
        call = {"x": 500, "y": 500, "risk": risk, **(args or {})}
        return [await actions.run("Click", call, seen, request) for _ in range(times)]

    return asyncio.run(clicks()), desktop, asked


def test_a_place_that_did_not_change_is_clicked():
    _, desktop, _ = click_on(picture(), picture())
    assert len(desktop.clicked) == 1


def test_another_window_at_the_place_is_not_clicked():
    (output,), desktop, _ = click_on(picture(1), picture(2))
    assert output.startswith("Not done: Another window")
    assert desktop.clicked == []


def test_a_changed_place_is_clicked_only_at_the_second_try():
    changed = picture(place=200)
    outputs, desktop, _ = click_on(picture(), changed, changed, times=2)
    assert outputs[0].startswith("Not done: That place has changed")
    assert len(desktop.clicked) == 1


def test_a_target_that_changes_during_the_question_is_not_clicked():
    (output,), desktop, asked = click_on(picture(1), picture(1), picture(2), risk="pay")
    assert len(asked) == 1
    assert output.startswith("Not done: Another window")
    assert desktop.clicked == []


@pytest.mark.parametrize(("found", "clicks"), [("Delete all", 0), ("Save as", 1), ("", 1)])
def test_an_old_label_needs_the_same_name(monkeypatch, found, clicks):
    from types import SimpleNamespace as Bag

    monkeypatch.setattr("winaloftlive.live.actions.pressable_at", lambda x, y: (found, "Button"))
    actions, desktop, _ = make()
    desktop.desktop_state = Bag(tree_state=Bag(interactive_nodes=[Bag(name="Save")]))
    run(actions, "Click", {"label": 0})
    assert len(desktop.clicked) == clicks


def quick(actions, text):
    return asyncio.run(actions.quick(local.parse(text), threading.Event()))


def test_quick_commands(monkeypatch):
    base = "winaloftlive.live.actions."
    monkeypatch.setattr(base + "win32gui.GetForegroundWindow", lambda: 7)
    monkeypatch.setattr(base + "win32gui.GetWindowRect", lambda _: (0, 0, 200, 100))
    monkeypatch.setattr(base + "pointer_overlay.root_window_at", lambda *_: 7)
    actions, desktop, _ = make()
    done = []
    desktop.quiet_scroll = lambda *args: done.append(args) or "Scrolled. It is at 40%."
    desktop.shortcut = done.append
    desktop.process_of = lambda _: "chrome"
    desktop.app = lambda mode, name, *_: done.append(name) or f"{name} launched."
    assert quick(actions, "scroll down") == "Scrolled down."
    assert quick(actions, "new tab") == "Opened a new tab."
    assert quick(actions, "open calculator") == "Opened Calculator."
    assert done == [((100, 50), False, 5), "ctrl+t", "Calculator"]
    desktop.process_of = lambda _: "photoshop"
    assert quick(actions, "new tab") is None  # Ctrl+T is something else there.
    desktop.app = lambda *_: "Calculator not found in start menu."
    assert quick(actions, "open calculator") is None
    monkeypatch.setattr(base + "pointer_overlay.root_window_at", lambda *_: 8)
    assert quick(actions, "scroll down") is None
    assert len(done) == 3


def test_the_mouse_clicks_where_a_quiet_click_did_nothing(monkeypatch):
    window = [5]
    monkeypatch.setattr(
        "winaloftlive.live.actions.pointer_overlay.root_window_at", lambda x, y: window[0]
    )
    actions, desktop, _ = make()
    quiet = []
    desktop.describe_target = lambda **_: {
        "name": "Next", "control_type": "button", "title": "", "process": "",
    }  # fmt: skip
    desktop.quiet_click = lambda loc, double: quiet.append(loc) or "Clicked."
    here, elsewhere = {"x": 500, "y": 500}, {"x": 100, "y": 100}
    assert not actions.had_no_effect()
    run(actions, "Click", here)
    run(actions, "Click", here)  # It worked, so the mouse stays free.
    assert len(quiet) == 2 and desktop.clicked == []
    assert actions.had_no_effect()
    run(actions, "Click", elsewhere)
    assert len(quiet) == 3 and desktop.clicked == []
    run(actions, "Click", here)
    assert len(quiet) == 3 and len(desktop.clicked) == 1
    assert not actions.had_no_effect()  # That was the mouse.
    window[0] = 6
    run(actions, "Click", here)
    assert len(quiet) == 4


def test_the_mouse_does_not_press_what_nobody_was_asked_about(monkeypatch):
    monkeypatch.setattr("winaloftlive.live.actions.pointer_overlay.root_window_at", lambda x, y: 5)
    actions, desktop, asked = make(allow=False)
    names = {"background": "Next"}
    desktop.quiet_click = lambda loc, double: "Clicked."
    desktop.describe_target = lambda background=False, **_: {
        "name": names["background"] if background else "",
        "control_type": "button", "title": "Mail", "process": "mail.exe",
    }  # fmt: skip
    run(actions, "Click", {"x": 1, "y": 1})
    assert actions.had_no_effect()
    names["background"] = "Send"
    assert run(actions, "Click", {"x": 1, "y": 1}).startswith("Not done")
    assert [question.target for question in asked] == ["Send"]
    assert desktop.clicked == []
