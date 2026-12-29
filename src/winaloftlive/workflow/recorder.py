"""Turns what the user shows into workflow steps.

Only clicks, the Enter key and which text box changed are looked at. Keys are not read,
and the text in a box is compared by a hash and never kept: a typed text becomes an input
of the workflow, such as {{subject}}.
"""

from __future__ import annotations

import ctypes
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Any

import pywintypes
import win32api
import win32con
import win32gui
from comtypes import COMError

from winaloftlive.desktop.background_press import Finder, PressError
from winaloftlive.desktop.background_type import TextFinder
from winaloftlive.uia.enums import PropertyId
from winaloftlive.workflow.store import MAX_STEPS

logger = logging.getLogger(__name__)

MAX_SECONDS = 600
_POLL_SECONDS = 0.008  # Short enough to see a quick click before the app reacts to it.
_LOOK_SECONDS = 0.25
_MAX_PARENTS = 4
_BROWSERS = re.compile(
    r" [-\u2013\u2014] (?:Google Chrome|Microsoft\u200b? Edge|Mozilla Firefox|Brave|Opera|Vivaldi)$"
)
_SHELL_WINDOWS = {
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW",
    "XamlExplorerHostIslandWindow", "Windows.UI.Core.CoreWindow",
}  # fmt: skip


def lasting_title(title: str) -> str:
    """Return the part of a window title that is the same next time.

    "Offer for Ann - Gmail - Google Chrome" becomes "Gmail - Google Chrome". The part
    that is left out often names a document or a person.
    """
    title = " ".join(title.replace("\u200b", "").split())
    browser = _BROWSERS.search(title)
    if browser:
        site = re.split(r" [-\u2013\u2014|] ", title[: browser.start()])[-1]
        return re.sub(r"^\(\d+\)\s*", "", site) + title[browser.start() :]
    return re.split(r" [-\u2013\u2014] ", title)[-1]


def input_name(box: str, used: set[str]) -> str:
    """Return a name for the text of a box that is not taken yet."""
    base = re.sub(r"\W+", "_", box.casefold()).strip("_")[:30] or "text"
    name, number = base, 2
    while name in used:
        name, number = f"{base}_{number}", number + 1
    used.add(name)
    return name


@dataclass
class Draft:
    """The steps so far, and what could not become a step."""

    steps: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    inputs: set[str] = field(default_factory=set)

    def click(self, name: str, kind: str, title: str, shell: bool = False) -> None:
        """Add a click on a control."""
        after = f"after step {len(self.steps)}"
        if shell:
            self.notes.append(
                f"{after}: a click on '{name or 'something'}' on the taskbar, desktop or Start "
                "menu. If it opened an app, add an App step."
            )
        elif not name:
            self.notes.append(f"{after}: a click on a {kind} without a name can't be repeated.")
        elif len(self.steps) < MAX_STEPS:
            args = {"name": name, "window_name": lasting_title(title)}
            self.steps.append({"tool": "BackgroundClick", "args": args})

    def typed(self, box: str, title: str, enter: bool, secret: bool) -> None:
        """Add a text box that the user has filled in, without the text."""
        after = f"after step {len(self.steps)}"
        if secret:
            self.notes.append(f"{after}: a password. The user has to type it themselves.")
        elif not box:
            self.notes.append(f"{after}: text in a box without a name can't be repeated.")
        elif len(self.steps) < MAX_STEPS:
            args: dict[str, Any] = {
                "name": box,
                "window_name": lasting_title(title),
                "text": f"{{{{{input_name(box, self.inputs)}}}}}",
                "clear": True,
            }
            if enter:
                args["press_enter"] = True
            self.steps.append({"tool": "BackgroundType", "args": args})


@dataclass
class _Box:
    """The text box that the user is in."""

    element: Any
    name: str
    title: str
    secret: bool
    before: int
    now: int
    lines: int
    enter: bool = False


class _Watcher(TextFinder):
    """Reads the control under the mouse and the box with the cursor."""

    def __init__(self, window: int) -> None:
        super().__init__(window, 0, text="", clear=False, press_enter=False, brief_focus=True)

    def pressed(self, x: int, y: int) -> tuple[str, str, bool]:
        """Return name and kind of the control at a point, and whether it is a text box."""
        element = self.client.ElementFromPointBuildCache(ctypes.wintypes.POINT(x, y), self.cache)
        inner = element
        walker = self.client.ControlViewWalker
        for _ in range(_MAX_PARENTS + 1):
            if not element:
                break
            if self.action(element):
                return element.CachedName or "", "text box", True
            if Finder.action(self, element):
                name = element.CachedName or (inner.CachedName if inner else "") or ""
                return name, element.CachedLocalizedControlType or "control", False
            element = walker.GetParentElementBuildCache(element, self.cache)
        return "", (inner.CachedLocalizedControlType if inner else "") or "place", False

    def focused(self) -> Any:
        """Return the text box with the cursor, or None."""
        element = self.client.GetFocusedElementBuildCache(self.cache)
        return element if element and self.action(element) else None

    def read(self, element: Any) -> tuple[int, int]:
        """Return a hash of what a box holds, and its number of lines."""
        value = self._value(element).strip()
        return hash(value), value.count("\n")

    def refresh(self, element: Any) -> None:
        """Do nothing: the user looks at the page, so it is up to date."""


def _down(key: int) -> bool:
    return bool(win32api.GetAsyncKeyState(key) & 0x8000)


class Recorder:
    """Records one demonstration at a time, while the bar says so."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        #: Tells the bar when a recording begins and ends. Runs on any thread.
        self.on_change: Callable[[bool], None] = lambda recording: None
        self.draft: Draft | None = None
        self.error = ""

    def running(self) -> bool:
        """Return whether a demonstration is being recorded."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Show that it records, and begin.

        Raises:
            RuntimeError: If it runs already.
        """
        with self._lock:
            if self.running():
                raise RuntimeError("A demonstration is being recorded already.")
            self.draft, self.error = Draft(), ""
            self._stop.clear()
            self.on_change(True)
            self._thread = threading.Thread(target=self._run, name="record", daemon=True)
            self._thread.start()

    @property
    def finished(self) -> bool:
        """Return whether the user ended it, and not the time limit or a failure."""
        return self._stop.is_set()

    def finish(self) -> None:
        """End the recording. The draft waits for ``stop``."""
        self._stop.set()

    def stop(self) -> Draft | None:
        """End the recording and return the draft, or None if there was none."""
        with self._lock:
            self._stop.set()
            if self._thread is not None:
                self._thread.join(5)
            draft, self.draft = self.draft, None
            return draft

    def _run(self) -> None:
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        try:
            self._watch()
        except Exception as error:
            logger.exception("Recording ended early")
            self.error = type(error).__name__
        finally:
            self.on_change(False)

    def _watch(self) -> None:
        draft = self.draft
        watcher = _Watcher(win32gui.GetDesktopWindow())
        swapped = win32api.GetSystemMetrics(win32con.SM_SWAPBUTTON)
        button = win32con.VK_RBUTTON if swapped else win32con.VK_LBUTTON
        was_down, enter_down = _down(button), _down(win32con.VK_RETURN)
        box: _Box | None = None
        next_look = 0.0
        end = monotonic() + MAX_SECONDS
        while not self._stop.is_set() and monotonic() < end:
            is_down = _down(button)
            enter = _down(win32con.VK_RETURN)
            if enter and not enter_down and box:
                box = self._look(watcher, box)
                if box:
                    box.enter = True
            if is_down and not was_down:
                point = win32api.GetCursorPos()
                hit = self._click(watcher, *point)
                box = self._leave(watcher, box, draft)
                if hit:
                    draft.click(*hit)
                next_look = 0.0
            was_down, enter_down = is_down, enter
            if monotonic() >= next_look:
                box = self._follow(watcher, box, draft)
                next_look = monotonic() + _LOOK_SECONDS
            sleep(_POLL_SECONDS)
        self._leave(watcher, box, draft)

    def _ours(self, window: int) -> bool:
        """Return whether a window must stay out of the recording."""
        from winaloftlive.tree.host_process import is_host_window
        from winaloftlive.tree.service import _excluded_process_names, _window_process_name

        excluded = _excluded_process_names()
        name = (_window_process_name(window) or "").casefold()
        return is_host_window(window) or (bool(excluded) and name in excluded)

    def _click(self, watcher: _Watcher, x: int, y: int) -> tuple[str, str, str, bool] | None:
        """Describe a click, or return None for one that is no step."""
        try:
            window = win32gui.GetAncestor(win32gui.WindowFromPoint((x, y)), win32con.GA_ROOT)
            if not window or self._ours(window):
                return None
            watcher.window = window
            name, kind, is_box = watcher.pressed(x, y)
            shell = win32gui.GetClassName(window) in _SHELL_WINDOWS
            return None if is_box else (name, kind, win32gui.GetWindowText(window), shell)
        except COMError, ValueError, pywintypes.error:
            return "", "control that did not answer", "", False

    def _look(self, watcher: _Watcher, box: _Box) -> _Box | None:
        """Note what the box holds now. A box that has gone keeps its last state."""
        try:
            box.now, box.lines = watcher.read(box.element)
        except COMError, ValueError, PressError, pywintypes.error:
            pass
        return box

    def _follow(self, watcher: _Watcher, box: _Box | None, draft: Draft) -> _Box | None:
        """Keep up with the text box that has the cursor, also when Tab moves it."""
        try:
            window = win32gui.GetForegroundWindow()
            if not window or self._ours(window):
                return box
            watcher.window = window
            element = watcher.focused()
            if box and element and watcher.client.CompareElements(element, box.element):
                lines = box.lines
                box = self._look(watcher, box)
                if box.enter and box.lines > lines:
                    box.enter = False  # Enter made a new line instead of sending.
                return box
            box = self._leave(watcher, box, draft)
            if element is None:
                return None
            secret = element.GetCachedPropertyValue(int(PropertyId.IsPasswordProperty)) is True
            state, lines = watcher.read(element)
            title = win32gui.GetWindowText(window)
            return _Box(element, element.CachedName or "", title, secret, state, state, lines)
        except COMError, ValueError, PressError, pywintypes.error:
            return box

    def _leave(self, watcher: _Watcher, box: _Box | None, draft: Draft) -> None:
        """Finish with a box. It becomes a step if its text has changed."""
        if box is None:
            return
        if not box.enter:  # After Enter, a chat box is empty again and a page may be gone.
            self._look(watcher, box)
        if box.now != box.before or box.enter:
            draft.typed(box.name, box.title, box.enter, box.secret)


recorder = Recorder()
