"""Type into a text box without the keyboard, also in a window that is covered.

There are three ways in, by the kind of box:

- A standard Windows text box takes the text as a message.
- A web page in Chrome, Edge or an Electron app gets a click and the characters as
  messages to its window. The page sees normal typing. Setting the value through UI
  Automation is not enough there: a rich text box shows the text, but the page is not
  told, and loses it.
- Any other box is set through UI Automation.

What the box holds afterwards is read back, because an app can ignore all three.
"""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from time import monotonic, sleep
from typing import Any

import pywintypes
import win32api
import win32con
import win32gui
import win32process
from comtypes import COMError

from winaloftlive.desktop.background_press import Finder, NotStarted, PressError, is_page_window
from winaloftlive.uia.enums import ControlType, PatternId, PropertyId

MAX_TEXT = 5000
NATIVE, PAGE, VALUE = "native", "page", "value"
_BOXES = {ControlType.EditControl, ControlType.DocumentControl, ControlType.ComboBoxControl}
_NATIVE_CLASSES = ("edit", "richedit", "windowsforms10.edit.", "windowsforms10.richedit")
_FOCUS_SECONDS = 1.5
_READ_SECONDS = 2.0
_CHUNK = 40  # Characters between two looks at which window is in front.
_CHUNK_SECONDS = 0.03
_ENTER_SECONDS = 0.15  # Enter may add a box and move the cursor to it.
_SPARE_SECONDS = 10.0
_IDLE_MS = 1500  # No key or mouse for this long before the front is borrowed.
_IDLE_WAIT_SECONDS = 8.0
_one_at_a_time = threading.Lock()  # Two texts sent at once would be mixed up.
_MESSAGE_TIMEOUT_MS = 2000
_EM_SETSEL, _EM_REPLACESEL = 0x00B1, 0x00C2
_ES_READONLY = 0x0800
_START, _END = 0, 1  # The two ends of a UI Automation text range.

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.PostMessageW.argtypes = (
    ctypes.c_void_p,
    ctypes.c_uint,
    ctypes.c_size_t,
    ctypes.c_ssize_t,
)


def clean_text(text: str) -> str:
    """Use one kind of line break, and refuse what is not text.

    Raises:
        ValueError: If the text is too long or holds control characters.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_TEXT:
        raise ValueError(f"text can have at most {MAX_TEXT} characters.")
    if any((ord(char) < 32 and char != "\n") or ord(char) == 127 for char in text):
        raise ValueError("text must not hold tabs or other control characters.")
    return text


def utf16_units(text: str) -> list[int]:
    """Return the codes that Windows sends for a text, two for an emoji."""
    data = text.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]


def typing_seconds(text: str) -> float:
    """Return how long typing this text may take at most."""
    return (
        _SPARE_SECONDS
        + len(text) / _CHUNK * _CHUNK_SECONDS * 2
        + text.count("\n") * _ENTER_SECONDS * 2
    )


def _same_text(text: str) -> str:
    return " ".join(text.replace("\u200b", "").replace("\ufeff", "").split())


def holds(value: str, text: str, old: str = "") -> bool:
    """Return whether a box with this value has taken the text.

    Args:
        value: What the box holds now.
        text: What was typed. Enter can move on to another box, so only its first
            line has to be there.
        old: What the text was added to. Empty when the box was cleared.
    """
    lines = [_same_text(line) for line in text.split("\n")]
    wanted = next((line for line in lines if line), "")
    found = _same_text(value)
    before = _same_text(old)
    if not found.startswith(before):
        return False
    added = found[len(before) :].strip()
    return added.startswith(wanted) if wanted else not added


def _is_native_box(handle: int | None) -> bool:
    if not handle:
        return False
    try:
        return win32gui.GetClassName(handle).casefold().startswith(_NATIVE_CLASSES)
    except pywintypes.error:
        return False


def _in_the_way(window: int) -> bool:
    """Return whether another window of the same app thread is in front.

    A click would then make Windows bring the app's other window forward.
    """
    front = win32gui.GetForegroundWindow()
    if not front or front == window:
        return False
    thread = win32process.GetWindowThreadProcessId
    return thread(front)[0] == thread(window)[0]


class TextFinder(Finder):
    """Finds text boxes instead of buttons, and types into them."""

    cannot = "No text box there can be typed into in the background. Use Type for this one."
    cannot_named = "No text box named '{name}' in that window can be typed into in the background."
    extra_properties = (
        PropertyId.IsValuePatternAvailableProperty,
        PropertyId.ValueIsReadOnlyProperty,
        PropertyId.IsPasswordProperty,
    )

    def __init__(
        self,
        window: int,
        deadline: float,
        *,
        text: str,
        clear: bool,
        press_enter: bool,
        brief_focus: bool = False,
    ) -> None:
        super().__init__(window, deadline)
        self.text, self.clear, self.press_enter = text, clear, press_enter
        self.brief_focus = brief_focus
        self.old = ""
        self.last_input = 0
        if is_page_window(window):
            self._stay_behind()

    def action(self, element: Any) -> str | None:
        if element.CachedControlType not in _BOXES:
            return None
        handle = element.CachedNativeWindowHandle
        if _is_native_box(handle):
            read_only = win32gui.GetWindowLong(handle, win32con.GWL_STYLE) & _ES_READONLY
            return None if read_only else NATIVE
        if (
            element.GetCachedPropertyValue(int(PropertyId.IsValuePatternAvailableProperty))
            is not True
            or element.GetCachedPropertyValue(int(PropertyId.ValueIsReadOnlyProperty)) is not False
        ):
            return None
        return PAGE if is_page_window(self.window) else VALUE

    def press(self, element: Any, action: str) -> str:
        """Type the text. Returns what the box holds afterwards."""
        if not _one_at_a_time.acquire(timeout=_FOCUS_SECONDS):
            raise NotStarted("Another text is still being typed, so this one was not.")
        front = win32gui.GetForegroundWindow()
        above = win32gui.GetWindow(self.window, win32con.GW_HWNDPREV)
        try:
            return self._type(element, action)
        finally:
            self._give_back(front, above)
            _one_at_a_time.release()

    def _give_back(self, front: int, above: int) -> None:
        """Return the front to the user's window if the app took it.

        Windows normally prevents that, but not once the PC has been idle for a while.
        """
        if front and front != self.window == win32gui.GetForegroundWindow():
            try:
                win32gui.SetForegroundWindow(front)
                win32gui.SetWindowPos(
                    self.window,
                    above or win32con.HWND_TOP,
                    *(0, 0, 0, 0),
                    win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
                )
            except pywintypes.error:
                pass  # The caller tells which window is in front.

    def _type(self, element: Any, action: str) -> str:
        secret = element.GetCachedPropertyValue(int(PropertyId.IsPasswordProperty)) is True
        if not self.clear and not secret:
            self.old = self._value(element)
        if action == NATIVE:
            self._type_native(element.CachedNativeWindowHandle)
        elif action == PAGE:
            self._type_page(element)
        else:
            if self.press_enter:
                raise NotStarted("Enter can't be pressed in this box in the background. Use Type.")
            if secret and not self.clear:
                raise NotStarted("This password box can't be added to. Pass clear=True.")
            self._pattern(element).SetValue(self.old + self.text)
        if secret:
            return "hidden (a password box)"
        return self._read_back(element)

    def _pattern(self, element: Any) -> Any:
        return element.GetCurrentPattern(int(PatternId.ValuePattern)).QueryInterface(
            self.core.IUIAutomationValuePattern
        )

    def _value(self, element: Any) -> str:
        if _is_native_box(element.CachedNativeWindowHandle):
            return _window_text(element.CachedNativeWindowHandle)
        self.refresh(element)
        return self._pattern(element).CurrentValue or ""

    def _read_back(self, element: Any) -> str:
        end = monotonic() + _READ_SECONDS
        value = None
        while True:
            try:
                value = self._value(element)
            except COMError, ValueError:
                # Enter may have closed the box or the page.
                if self.press_enter or "\n" in self.text:
                    return "gone: the app moved on after Enter"
                raise
            if holds(value, self.text, self.old):
                return "" if not value.strip() else repr(value.strip()[:200])
            if monotonic() >= end:
                if self.press_enter:  # Enter often empties the box, as in a chat.
                    return f"{value.strip()[:200]!r} after Enter"
                raise PressError(f"The box holds {value.strip()[:200]!r} instead of the text.")
            sleep(0.1)

    def _type_native(self, handle: int) -> None:
        length = _send(handle, win32con.WM_GETTEXTLENGTH, 0, 0)
        _send(handle, _EM_SETSEL, 0 if self.clear else length, -1 if self.clear else length)
        text = ctypes.create_unicode_buffer(self.text.replace("\n", "\r\n"))
        _send(handle, _EM_REPLACESEL, 1, ctypes.addressof(text))
        if self.press_enter:
            _key(handle, win32con.VK_RETURN)

    def _type_page(self, element: Any) -> None:
        borrowed = self.brief_focus and _in_the_way(self.window)
        if borrowed:
            self._wait_for_idle()
        else:
            self._stay_behind()
        end = monotonic() + typing_seconds(self.text)
        box = element.CurrentBoundingRectangle
        x, y = win32gui.ScreenToClient(
            self.window, ((box.left + box.right) // 2, (box.top + box.bottom) // 2)
        )
        place = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        _post(self.window, win32con.WM_MOUSEMOVE, 0, place)
        _post(self.window, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, place)
        _post(self.window, win32con.WM_LBUTTONUP, 0, place)
        if not _until(lambda: bool(element.CurrentHasKeyboardFocus)):
            raise NotStarted("The box did not take the cursor, so no text was typed.")
        self._place_cursor(element)
        units = utf16_units(self.text)
        for index, unit in enumerate(units):
            if index % _CHUNK == 0 and index:
                sleep(_CHUNK_SECONDS)
                self._stay_behind(borrowed)
                if monotonic() >= end:
                    raise PressError("The app was too slow, so only a part of the text was typed.")
            if unit == 10:
                _key(self.window, win32con.VK_RETURN)
                sleep(_ENTER_SECONDS)
            else:
                _post(self.window, win32con.WM_CHAR, unit, 1)
        if self.press_enter:
            sleep(_ENTER_SECONDS)
            _key(self.window, win32con.VK_RETURN)

    def _place_cursor(self, element: Any) -> None:
        """Empty the box, or put the cursor at its end.

        The page follows a moment later. Text sent too early would be selected and lost.
        """
        pattern = element.GetCurrentPattern(int(PatternId.TextPattern)).QueryInterface(
            self.core.IUIAutomationTextPattern
        )
        if self.clear and not self._value(element).strip():
            return
        text_range = pattern.DocumentRange
        if not self.clear:
            text_range.MoveEndpointByRange(_START, text_range, _END)

        def selected() -> bool:
            self.refresh(element)
            ranges = pattern.GetSelection()
            if not ranges or not ranges.Length:
                return False
            now = ranges.GetElement(0)
            if self.clear:
                return bool(now.GetText(1))
            return not now.GetText(1) and not now.CompareEndpoints(_END, text_range, _END)

        text_range.Select()
        if not _until(selected) and self.clear:
            raise PressError("The old text could not be selected, so no text was typed.")
        sleep(_CHUNK_SECONDS * 3)
        if self.clear:
            _key(self.window, win32con.VK_BACK)
            if not _until(lambda: not self._value(element).strip()):
                raise PressError("The old text could not be removed, so no text was typed.")

    def _wait_for_idle(self) -> None:
        """Wait until the user leaves keyboard and mouse alone for a moment."""
        end = monotonic() + _IDLE_WAIT_SECONDS
        while win32api.GetTickCount() - win32api.GetLastInputInfo() < _IDLE_MS:
            if monotonic() >= end:
                raise PressError("The user is busy with the keyboard or mouse. Try again later.")
            sleep(0.1)
        self.last_input = win32api.GetLastInputInfo()

    def _stay_behind(self, borrowed: bool = False) -> None:
        """Stop before the user's own window or keys are affected."""
        if borrowed and win32api.GetLastInputInfo() != self.last_input:
            raise PressError("The user came back, so only a part of the text was typed.")
        if _in_the_way(self.window) and (borrowed or not self.brief_focus):
            raise PressError(
                "The user is in another window of the same app, and typing here would take them "
                "out of it. Try again when another app is in front, or pass brief_focus=True to "
                "borrow the front for a moment."
            )


def _until(check: Callable[[], bool]) -> bool:
    end = monotonic() + _FOCUS_SECONDS
    while not check():
        if monotonic() >= end:
            return False
        sleep(0.03)
    return True


def _post(window: int, message: int, wparam: int, lparam: int) -> None:
    if not _user32.PostMessageW(window, message, wparam, lparam):
        raise PressError("Windows did not pass the text on to the app.")


def _key(window: int, key: int) -> None:
    scan = _user32.MapVirtualKeyW(key, 0) << 16
    _post(window, win32con.WM_KEYDOWN, key, 1 | scan)
    _post(window, win32con.WM_KEYUP, key, 0xC0000001 | scan)


def _send(window: int, message: int, wparam: int, lparam: int) -> int:
    try:
        return win32gui.SendMessageTimeout(
            window, message, wparam, lparam, win32con.SMTO_ABORTIFHUNG, _MESSAGE_TIMEOUT_MS
        )[1]
    except pywintypes.error as error:
        raise PressError("The app did not answer.") from error


def _window_text(handle: int) -> str:
    length = _send(handle, win32con.WM_GETTEXTLENGTH, 0, 0)
    buffer = ctypes.create_unicode_buffer(length + 1)
    _send(handle, win32con.WM_GETTEXT, length + 1, ctypes.addressof(buffer))
    return buffer.value
