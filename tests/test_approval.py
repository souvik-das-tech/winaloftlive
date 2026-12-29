"""Asking first: which actions need the user's yes, and what happens after each answer."""

import asyncio
import threading
from unittest.mock import Mock

import numpy as np
import pytest

from winaloftlive.desktop import approval
from winaloftlive.desktop.approval import DELETE, PAY, SEND
from winaloftlive.live.actions import Actions
from winaloftlive.live.gate import Question
from winaloftlive.live.screen import Frame
from winaloftlive.toolkit import Toolbox
from winaloftlive.tools import background

FRAME = Frame(b"", (0, 0, 1000, 1000), np.zeros((54, 96), dtype=np.float32))


@pytest.mark.parametrize(
    "name,kind,effect",
    [
        ("Pay now", "Button", PAY),
        ("Place order", "Button", PAY),
        ("Send", "Button", SEND),
        ("Publish", "ButtonControl", SEND),
        ("Delete", "MenuItem", DELETE),
        ("পাঠান", "Button", SEND),
        ("মুছে ফেলুন", "Button", DELETE),
        ("删除", "Button", DELETE),
        ("Löschen", "Button", DELETE),
        ("Delete", "Hyperlink", DELETE),
        ("Save", "Button", None),
        ("Cancel", "Button", None),
        ("Don't delete", "Button", None),
        ("Format painter", "Button", None),
        ("Remove formatting", "Button", None),
        ("Payments report", "Button", None),
        ("Pay your bill", "ListItem", None),
        ("How to delete a branch in Git", "Hyperlink", None),
        ("", "Button", None),
    ],
)
def test_buttons_are_judged_by_their_name(name, kind, effect):
    assert approval.effect_of_press(name, kind) == effect


@pytest.mark.parametrize(
    "keys,process,title,effect",
    [
        ("enter", "WhatsApp.exe", "Ann", SEND),
        ("ctrl+enter", "chrome.exe", "Inbox - Gmail - Google Chrome", SEND),
        ("enter", "chrome.exe", "News - Google Chrome", None),
        ("delete", "explorer.exe", "Documents", DELETE),
        ("delete", "notepad.exe", "Untitled", None),
        ("ctrl+c", "WhatsApp.exe", "Ann", None),
    ],
)
def test_keys_are_judged_by_the_app(keys, process, title, effect):
    assert approval.effect_of_keys(keys, process, title) == effect


def test_hidden_characters_are_shown():
    assert approval.visible("a\u202eb") == "a<U+202E>b"


def test_the_question_says_where_and_what():
    text = Question("Press?", "hello", SEND, "WhatsApp").text()
    assert "WhatsApp" in text and "send" in text and text.endswith("hello")


class _Case:
    """One background click with a fake desktop, and an answer that is ready."""

    def __init__(self, targets, answer="deny", mode="risky"):
        self.desktop = Mock()
        self.desktop.describe_target.side_effect = [
            {"name": name, "control_type": "Button", "title": "Shop", "process": "shop.exe"}
            for name in targets
        ]
        self.desktop.background_click.return_value = "Pressed."
        self.asked = []

        async def ask(question):
            self.asked.append(question)
            return answer

        toolbox = Toolbox()
        background.register(toolbox, get_desktop=lambda: self.desktop)
        self.actions = Actions(toolbox, self.desktop, ask=ask, ask_before=lambda: mode)

    def press(self):
        call = self.actions.run("BackgroundClick", {"name": "x", "risk": "safe"}, FRAME, threading.Event())
        return asyncio.run(call)

    @property
    def pressed(self):
        return self.desktop.background_click.called


def test_a_harmless_button_is_pressed_without_asking():
    case = _Case(["Save"])
    assert case.press() == "Pressed."
    assert not case.asked


def test_allow_lets_the_press_through():
    case = _Case(["Send", "Send"], "allow")
    assert case.press() == "Pressed."
    assert len(case.asked) == 1


@pytest.mark.parametrize("answer", ["deny", "timeout"])
def test_anything_else_stops_it(answer):
    case = _Case(["Send", "Send"], answer)
    assert case.press().startswith("Not done")
    assert not case.pressed


@pytest.mark.parametrize("later", ["Delete", "Save"])
def test_another_target_after_the_answer_stops_it(later):
    case = _Case(["Send", later], "allow")
    assert "screen changed" in case.press()
    assert not case.pressed


def test_never_and_always():
    case = _Case(["Send"], mode="never")
    assert case.press() == "Pressed." and not case.asked
    case = _Case(["Save"], mode="always")
    assert case.press().startswith("Not done") and len(case.asked) == 1


def test_a_button_that_changed_during_the_press_is_noticed():
    def check(approved, name):
        gated = approval.gated.set(True)
        token = approval.approved_target.set(approved)
        try:
            return approval.changed_since(name, "Button")
        finally:
            approval.approved_target.reset(token)
            approval.gated.reset(gated)

    assert check(None, "Delete")
    assert check("Send", "Delete")
    assert not check("send", "Send")
    assert not check(None, "Save")
    assert not approval.changed_since("Delete", "Button")  # Not called through the gate.
