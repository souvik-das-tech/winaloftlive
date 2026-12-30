"""Win32 parts of the bar: global shortcut, keyboard focus, and staying out of the picture."""

from __future__ import annotations

import ctypes
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes

import win32con
import win32gui
import win32process
from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_WDA_EXCLUDEFROMCAPTURE = 0x11
_MOD_NOREPEAT = 0x4000
_MODIFIERS = {"ctrl": 2, "alt": 1, "shift": 4, "win": 8}
_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "pause": 0x13}
_HOTKEY_ID = 0x574C
_WM_QUERYOPEN = 0x13


def hide_from_capture(handle: int) -> None:
    """Keep the bar out of every screenshot, so Gemini sees what is behind it."""
    if not _user32.SetWindowDisplayAffinity(wintypes.HWND(handle), _WDA_EXCLUDEFROMCAPTURE):
        logger.warning("The bar could not be kept out of the picture")


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """Return modifiers and key code of a shortcut such as ``Ctrl+Alt+Space``."""
    *modifiers, key = (part.strip().lower() for part in text.split("+"))
    if not modifiers or any(name not in _MODIFIERS for name in modifiers):
        return None
    mask = sum({_MODIFIERS[name] for name in modifiers})
    if key in _KEYS:
        return mask, _KEYS[key]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return mask, ord(key.upper())
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return mask, 0x6F + int(key[1:])
    return None


def hotkey_from(key: int, modifiers: Qt.KeyboardModifier) -> str | None:
    """Return the shortcut that was just pressed, as ``parse_hotkey`` reads it.

    Args:
        key: The virtual key code of Windows.
        modifiers: What was held down.
    """
    held = (
        ("Ctrl", Qt.KeyboardModifier.ControlModifier),
        ("Alt", Qt.KeyboardModifier.AltModifier),
        ("Shift", Qt.KeyboardModifier.ShiftModifier),
        ("Win", Qt.KeyboardModifier.MetaModifier),
    )
    names = {code: name.capitalize() for name, code in _KEYS.items()}
    if 0x70 <= key <= 0x87:
        name = f"F{key - 0x6F}"
    elif 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A:
        name = chr(key)
    else:
        name = names.get(key)
    if name is None:
        return None
    return "+".join([word for word, flag in held if modifiers & flag] + [name])


def unfit(text: str) -> str:
    """Return why a shortcut should not be taken from all other apps, or an empty string."""
    parsed = parse_hotkey(text)
    if parsed is None or parsed[0] == _MODIFIERS["shift"]:
        return "Hold Ctrl or Alt, and press another key."
    mask, key = parsed
    if text in ("Alt+F4", "Alt+Tab", "Alt+Shift+Tab", "Ctrl+Alt+Tab", "Ctrl+Shift+Tab"):
        return "Windows and other apps need that one. Try another."
    if mask.bit_count() == 1 and key != _KEYS["space"] and key < 0x70:
        return "Other apps use that one a lot. Hold a second key too, such as Ctrl and Alt."
    return ""


class Hotkey(QAbstractNativeEventFilter):
    """One shortcut that works in every app."""

    def __init__(self, pressed: Callable[[], None]) -> None:
        super().__init__()
        self._pressed = pressed
        self.current: str | None = None

    def register(self, wanted: list[str]) -> str | None:
        """Take the first shortcut that no other app holds. Call on the UI thread."""
        for text in wanted:
            parsed = parse_hotkey(text)
            if parsed and _user32.RegisterHotKey(
                None, _HOTKEY_ID, parsed[0] | _MOD_NOREPEAT, parsed[1]
            ):
                self.current = text
                return text
        return None

    def release(self) -> None:
        """Give the shortcut back."""
        if self.current:
            _user32.UnregisterHotKey(None, _HOTKEY_ID)
            self.current = None

    def nativeEventFilter(self, kind: object, message: object) -> tuple[bool, int]:
        """Qt hands over every Windows message of the UI thread."""
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == win32con.WM_HOTKEY and msg.wParam == _HOTKEY_ID:
            self._pressed()
            return True, 0
        return False, 0


class TaskbarButton(QWidget):
    """A window that is always minimized, so that the app has a place in the taskbar."""

    pressed = Signal()
    closed = Signal()

    def __init__(self, icon: QIcon) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle("WinAloftLive")
        self.setWindowIcon(icon)

    def nativeEvent(self, kind: object, message: object) -> tuple[bool, int]:
        """Windows asks before it opens a minimized window. Open the bar instead."""
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == _WM_QUERYOPEN:
            QTimer.singleShot(0, self.pressed)
            return True, 0
        return False, 0

    def closeEvent(self, event: QCloseEvent) -> None:
        """Close in the taskbar menu ends the app."""
        event.accept()
        QTimer.singleShot(0, self.closed)


def _is_own(window: int) -> bool:
    try:
        return win32process.GetWindowThreadProcessId(window)[1] == os.getpid()
    except Exception:
        return False


class WorkWindow:
    """Remembers the window that the user worked in before the bar got the focus."""

    def __init__(self) -> None:
        self._last = 0

    def look(self) -> None:
        """Note the window in front. Call a few times a second."""
        window = win32gui.GetForegroundWindow()
        if window and not _is_own(window):
            self._last = window

    def current(self) -> int:
        """Return the user's window, also while the bar has the focus."""
        self.look()
        return self._last if win32gui.IsWindow(self._last) else 0

    def give_back_focus(self) -> None:
        """Let typed keys go to the user's window again."""
        if not _is_own(win32gui.GetForegroundWindow()):
            return
        window = self.current()
        if not window:
            return
        try:
            win32gui.SetForegroundWindow(window)
        except Exception:
            logger.debug("The focus could not be given back", exc_info=True)
            return
        deadline = time.monotonic() + 0.4
        while win32gui.GetForegroundWindow() != window and time.monotonic() < deadline:
            time.sleep(0.02)


@contextmanager
def click_through(handle: int, points: list[list[int]]) -> Iterator[None]:
    """Let clicks at these points reach the window under the bar."""
    try:
        left, top, right, bottom = win32gui.GetWindowRect(handle)
        covered = win32gui.IsWindowVisible(handle) and any(
            left <= x < right and top <= y < bottom for x, y in points
        )
    except Exception:
        covered = False
    if not covered:
        yield
        return
    style = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
    win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, style | win32con.WS_EX_TRANSPARENT)
    try:
        yield
    finally:
        win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE, style)
