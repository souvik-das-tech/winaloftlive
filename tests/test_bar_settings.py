"""The settings in the bar."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from winaloftlive.live import local
from winaloftlive.ui.bar import Bar
from winaloftlive.ui.options import QUICK_COMMANDS
from winaloftlive.ui.window import hotkey_from, parse_hotkey, unfit
from winaloftlive.updates import Update, newest

CTRL, ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier


@pytest.fixture
def bar():
    QApplication.instance() or QApplication([])
    bar = Bar()
    bar.place(None, None)
    bar.options.show_ask("risky")
    bar.options.show_hotkey("Ctrl+Alt+Space")
    bar.show()
    yield bar
    bar.close()


def heard(signal):
    said = []
    signal.connect(lambda *values: said.append(values[0] if values else None))
    return said


def press(widget, key, code, modifiers):
    QApplication.sendEvent(
        widget, QKeyEvent(QEvent.Type.KeyPress, key, modifiers, 0, code, 0)
    )


def test_a_choice_is_passed_on_once(bar):
    chosen = heard(bar.options.ask_chosen)
    bar._gear.click()
    bar.options._ask_row.click()
    bar.options._choices["never"].click()
    assert chosen == ["never"]


def test_showing_the_saved_choice_does_not_choose_it(bar):
    options = bar.options
    chosen = heard(options.ask_chosen)
    options.show_ask("never")
    assert options._choices["never"].isChecked() and not options._warning.isHidden()
    options.show_ask("always")
    assert options._warning.isHidden() and not chosen


def test_a_question_takes_the_place_of_the_settings(bar):
    bar._gear.click()
    bar.show_question("Press Pay?", "")
    assert not bar.options.isVisible() and bar._question.isVisible()
    assert not bar._gear.isEnabled()
    bar.close_question()
    assert bar._gear.isEnabled()


def test_an_answer_waits_until_the_settings_are_closed(bar):
    bar._gear.click()
    bar.show_reply("Done.")
    assert bar.options.isVisible() and not bar._sheet.isVisible()
    bar._gear.click()
    assert bar._sheet.isVisible() and not bar.options.isVisible()


def test_a_new_shortcut_is_caught(bar):
    options = bar.options
    began, ended = heard(options.capture_began), heard(options.capture_ended)
    pressed = heard(options.hotkey_pressed)
    bar._gear.click()
    options.open("hotkey")
    options._change.click()
    press(options._keys, Qt.Key.Key_Control, 0x11, CTRL)
    press(options._keys, Qt.Key.Key_K, 0x4B, CTRL | ALT)
    assert pressed == ["Ctrl+Alt+K"] and began and not ended
    options.end_capture()
    assert len(ended) == 1


def test_leaving_the_page_ends_the_wait_for_a_shortcut(bar):
    ended = heard(bar.options.capture_ended)
    bar._gear.click()
    bar.options.open("hotkey")
    bar.options._change.click()
    bar._gear.click()
    assert len(ended) == 1


def test_which_shortcuts_are_fit():
    assert hotkey_from(0x20, CTRL) == "Ctrl+Space"
    assert hotkey_from(0x74, CTRL | ALT) == "Ctrl+Alt+F5"
    assert hotkey_from(0xBA, CTRL) is None
    for good in ("Ctrl+Space", "Ctrl+Alt+K", "Ctrl+F9"):
        assert parse_hotkey(good) and not unfit(good)
    for bad in ("?", "K", "Shift+K", "Ctrl+C", "Alt+F4", "Alt+Tab"):
        assert unfit(bad)


def test_instructions_are_saved_without_blank_ends(bar):
    saved = heard(bar.options.instructions_saved)
    bar.options.open("wishes")
    bar.options._wishes.setPlainText(" Keep mails short.\n")
    bar.options._save.click()
    assert saved == ["Keep mails short."]
    bar.options.open("wishes")
    bar.options._wishes.setPlainText("x" * 2001)
    assert not bar.options._save.isEnabled()


def test_the_shown_quick_commands_work():
    for command, _ in QUICK_COMMANDS:
        assert local.parse(command), command
    assert local.parse("scroll up a little")


def test_the_newest_version():
    releases = [{"tag_name": "v1.9.0"}, {"tag_name": "v1.10.0"}, {"tag_name": "nightly"},
                {"tag_name": "v3.0.0", "draft": True}]  # fmt: skip
    found = newest(releases, "1.0.1")
    assert isinstance(found, Update) and found.version == "1.10.0"
    assert found.page.endswith("/releases/tag/v1.10.0")
    assert newest(releases, "1.10.0") is None and newest([], "1.0.1") is None
