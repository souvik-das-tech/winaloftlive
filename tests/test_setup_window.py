"""The window that asks for the key."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QElapsedTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit  # noqa: E402

from winaloftlive.ui.setup import SetupWindow  # noqa: E402

KEY = "AQ.test-key-0123456789-abcdef"


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def wait_for(qt, done):
    clock = QElapsedTimer()
    clock.start()
    while not done() and clock.elapsed() < 5000:
        qt.processEvents()
    assert done()


def test_a_good_key_is_handed_over(qt):
    window, got = SetupWindow(lambda key: ""), []
    window.ready.connect(got.append)
    window.bring_up()
    assert not window._start.isEnabled()
    window._field.setText(f" GEMINI_KEY={KEY} ")
    window._start.click()
    wait_for(qt, lambda: got)
    assert got == [KEY]
    window.close()


def test_a_bad_key_can_be_corrected(qt):
    window, got = SetupWindow(lambda key: "Google said no."), []
    window.ready.connect(got.append)
    window.bring_up()
    window._field.setText(KEY)
    window._start.click()
    wait_for(qt, lambda: window._message.text() == "Google said no.")
    assert not got and window._field.isEnabled() and window._start.isEnabled()
    window.close()


def test_the_key_is_hidden_and_not_kept(qt):
    window = SetupWindow(lambda key: "")
    window.bring_up()
    assert window._field.echoMode() == QLineEdit.EchoMode.Password
    window._field.setText(KEY)
    window.close()
    window.bring_up()
    assert window._field.text() == ""
    window.close()


def test_no_text_is_cut_off(qt):
    window = SetupWindow(lambda key: "")
    window.bring_up()
    qt.processEvents()
    for label in window.findChildren(QLabel):
        if label.text():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    window.close()
