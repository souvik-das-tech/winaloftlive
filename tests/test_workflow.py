"""Workflow: what can be saved, how it is run, and what a demonstration becomes."""

import asyncio
import json

import pytest

from winaloftlive.toolkit import NotAllowed, Toolbox, ToolError
from winaloftlive.tools import workflow as tool
from winaloftlive.workflow import WorkflowStore, fill, inputs_of
from winaloftlive.workflow import recorder as rec
from winaloftlive.workflow.store import MAX_STEPS, WorkflowError, check_steps, slug

CLICK = {"tool": "BackgroundClick", "args": {"name": "Save", "window_name": "Notepad"}}
TYPE = {
    "tool": "BackgroundType",
    "args": {"name": "Subject", "window_name": "Mail", "text": "{{subject}}", "clear": True},
}


@pytest.mark.parametrize("name,saved", [("Send Report", "send-report"), ("a_b", "a-b")])
def test_names_become_file_names(name, saved):
    assert slug(name) == saved


@pytest.mark.parametrize("name", ["", "../x", "a/b", "c:x", "con", "x" * 49, "রিপোর্ট"])
def test_names_that_are_no_file_names_are_refused(name):
    with pytest.raises(WorkflowError):
        slug(name)


@pytest.mark.parametrize(
    "steps",
    [
        [],
        "not json",
        [CLICK] * (MAX_STEPS + 1),
        [{"tool": "PowerShell", "args": {"command": "x"}}],
        [{"tool": "Workflow", "args": {"mode": "run", "name": "x"}}],
        [{"tool": "BackgroundClick", "args": {"name": "Save"}}],
        [{"tool": "BackgroundClick", "args": {**CLICK["args"], "label": 3}}],
        [{"tool": "App", "args": {"mode": "launch_executable", "name": "x"}}],
        [{"tool": "Wait", "args": {"duration": [1]}}],
        [{**CLICK, "note": "x"}],
    ],
)
def test_wrong_steps_are_refused(steps):
    with pytest.raises(WorkflowError):
        check_steps(steps)


def test_inputs_are_filled_in_once():
    steps = [TYPE, CLICK]
    assert inputs_of(steps) == ["subject"]
    assert fill(steps, {"subject": "{{other}}"})[0]["args"]["text"] == "{{other}}"
    assert TYPE["args"]["text"] == "{{subject}}"


@pytest.mark.parametrize("inputs", [{}, {"subject": "a", "body": "b"}])
def test_inputs_must_fit(inputs):
    with pytest.raises(WorkflowError):
        fill([TYPE], inputs)


def test_a_workflow_survives_the_disk(tmp_path):
    store = WorkflowStore(tmp_path / "new")
    assert store.names() == []
    assert store.save("Mein Bericht", [TYPE], "Für Ann") == "mein-bericht"
    assert store.load("mein-bericht") == {"description": "Für Ann", "steps": [TYPE]}
    with pytest.raises(WorkflowError, match="exists already"):
        store.save("mein-bericht", [CLICK])
    store.save("mein-bericht", [CLICK], overwrite=True)
    assert store.delete("mein-bericht") == "mein-bericht"
    assert store.names() == []


def test_an_edited_file_is_checked_again(tmp_path):
    steps = [{"tool": "PowerShell", "args": {"command": "x"}}]
    (tmp_path / "bad.json").write_text(json.dumps({"steps": steps}), "utf-8")
    with pytest.raises(WorkflowError):
        WorkflowStore(tmp_path).load("bad")


class _Host:
    """Stands for the part of the app that runs steps and asks."""

    def __init__(self, press, allowed=True):
        self.press = press
        self.allowed = allowed

    async def step(self, name, args):
        return self.press(**args)

    async def confirm(self, question):
        if not self.allowed:
            raise NotAllowed("no")


def _workflow(tmp_path, monkeypatch, press, allowed=True):
    monkeypatch.setattr(tool, "_PAUSE_SECONDS", 0)
    toolbox = Toolbox()
    tool.register(toolbox, get_desktop=lambda: None, store=WorkflowStore(tmp_path))
    toolbox.host = _Host(press, allowed)
    return lambda **arguments: asyncio.run(toolbox.tools["Workflow"].call(arguments))


def test_a_run_stops_at_the_first_failure(tmp_path, monkeypatch):
    pressed = []

    def press(name: str, window_name: str) -> str:
        pressed.append(name)
        if name == "Bad":
            raise ValueError("it broke")
        return f"Pressed {name}"

    call = _workflow(tmp_path, monkeypatch, press)
    steps = [
        {"tool": "BackgroundClick", "args": {"name": name, "window_name": "x"}}
        for name in ("Save", "Bad", "Never")
    ]
    call(mode="save", name="job", steps=json.dumps(steps))
    with pytest.raises(ToolError, match="step 2 of 3") as error:
        call(mode="run", name="job")
    assert "Pressed Save" in str(error.value)
    assert pressed == ["Save", "Bad"]


def test_a_step_waits_for_its_window(tmp_path, monkeypatch):
    tries = []

    def press(name: str, window_name: str) -> str:
        tries.append(name)
        if len(tries) == 1:
            raise ValueError("No open window has 'x' in its title.")
        return "Pressed"

    call = _workflow(tmp_path, monkeypatch, press)
    call(mode="save", name="job", steps=json.dumps([CLICK]))
    assert "is done" in call(mode="run", name="job")
    assert len(tries) == 2


def test_recording_needs_a_yes(tmp_path, monkeypatch):
    call = _workflow(tmp_path, monkeypatch, lambda: "", allowed=False)
    started = []
    monkeypatch.setattr(rec.recorder, "start", lambda: started.append(1))
    with pytest.raises(NotAllowed):
        call(mode="record_start")
    assert started == []


@pytest.mark.parametrize(
    "title,lasting",
    [
        ("Offer for Ann - Gmail - Google Chrome", "Gmail - Google Chrome"),
        ("(3) WhatsApp - Google Chrome", "WhatsApp - Google Chrome"),
        ("letter.txt - Notepad", "Notepad"),
        ("Calculator", "Calculator"),
    ],
)
def test_the_changing_part_of_a_title_is_left_out(title, lasting):
    assert rec.lasting_title(title) == lasting


def test_input_names_are_different():
    used: set[str] = set()
    names = [rec.input_name(box, used) for box in ("Your name", "Your name", "?!")]
    assert names == ["your_name", "your_name_2", "text"]


def test_a_demonstration_becomes_steps_without_the_text():
    draft = rec.Draft()
    draft.typed("Subject", "Mail", enter=False, secret=False)
    draft.typed("Password", "Mail", enter=True, secret=True)
    draft.click("Save", "button", "a.txt - Notepad")
    draft.click("", "image", "Paint")
    draft.click("Start", "button", "", shell=True)
    assert check_steps(draft.steps) == [TYPE, CLICK]
    assert len(draft.notes) == 3 and "password" in draft.notes[0]


def test_enter_is_kept_as_a_part_of_typing():
    draft = rec.Draft()
    draft.typed("Message", "Chat", enter=True, secret=False)
    assert draft.steps[0]["args"]["press_enter"] is True
