"""Press a control through UI Automation, without the mouse or the keyboard focus.

The app itself is asked to press its button, so the user can keep working in
another window, and the button may be covered. Every press runs on a thread of
its own with its own UI Automation client: an app that opens a dialog often
answers only once that dialog has closed, and must not hold up other tools.

A press has two steps. The control is found first. The caller then does its own
checks, and the control is looked at once more right before it is pressed.
"""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Any

import pywintypes
import win32con
import win32gui
from comtypes import COMError

from winaloftlive.desktop.utils import normalize_text, normalize_window_title
from winaloftlive.desktop.pointer_overlay import root_window_at
from winaloftlive.uia.enums import ControlType, PatternId, PropertyId, TreeScope

LOCATE_SECONDS = 8.0
# How long an app gets to answer a press. One that opens a dialog may not answer.
ANSWER_SECONDS = 1.0
# The same where the answer holds nothing to report. A button that opens a dialog often answers
# only once that dialog has closed.
PATIENCE_SECONDS = 0.4
_RECHECK_SECONDS = 3.0
_MAX_ELEMENTS = 3000
_MAX_DEPTH = 80
_MAX_PARENTS = 3
_COINIT_MULTITHREADED = 0
_E_ACCESSDENIED = -2147024891
_ERROR_ACCESS_DENIED = 5
_REFRESH_SECONDS = 0.06
_SETTLE_SECONDS = 0.2  # Many apps report the new state a moment after the press.
_TOGGLE_STATES = {0: "off", 1: "on", 2: "partly on"}
_IGNORE_CASE = 1
_LEGACY_DEFAULT_ACTION = 30100

_INVOKE, _TOGGLE, _SELECT, _EXPAND, _DEFAULT = "invoke", "toggle", "select", "expand", "default"
_AVAILABLE = {
    _INVOKE: PropertyId.IsInvokePatternAvailableProperty,
    _TOGGLE: PropertyId.IsTogglePatternAvailableProperty,
    _SELECT: PropertyId.IsSelectionItemPatternAvailableProperty,
    _EXPAND: PropertyId.IsExpandCollapsePatternAvailableProperty,
}
_USUAL_ORDER = (_INVOKE, _TOGGLE, _SELECT, _EXPAND)
# A click on these chooses them. In a file list, Invoke would open the file instead.
_CHOSEN = (_SELECT, _INVOKE, _TOGGLE, _EXPAND)
_ORDER = {
    ControlType.CheckBoxControl: (_TOGGLE, _INVOKE, _SELECT),
    ControlType.RadioButtonControl: _CHOSEN,
    ControlType.TabItemControl: _CHOSEN,
    ControlType.ListItemControl: _CHOSEN,
    ControlType.TreeItemControl: _CHOSEN,
    ControlType.DataItemControl: _CHOSEN,
    ControlType.ComboBoxControl: (_EXPAND, _INVOKE),
    # Containers are pressed only where the app gives them a press of their own.
    ControlType.GroupControl: (_INVOKE, _TOGGLE),
    ControlType.CustomControl: (_INVOKE, _TOGGLE, _SELECT),
    ControlType.TextControl: (_INVOKE,),
    ControlType.ImageControl: (_INVOKE, _TOGGLE),
}
_NEVER = {
    ControlType.EditControl,
    ControlType.DocumentControl,
    ControlType.WindowControl,
    ControlType.PaneControl,
    ControlType.ScrollBarControl,
    ControlType.SliderControl,
    ControlType.SpinnerControl,
    ControlType.TitleBarControl,
}
# Old apps offer only a default action. Trust it where a press is what it means.
_DEFAULT_ACTION_TYPES = {
    ControlType.ButtonControl,
    ControlType.HyperlinkControl,
    ControlType.MenuItemControl,
    ControlType.CheckBoxControl,
    ControlType.RadioButtonControl,
    ControlType.SplitButtonControl,
}


# What a click runs, unlike a list item or a text, which it only selects.
_PRESSED = _DEFAULT_ACTION_TYPES | {ControlType.ListItemControl, ControlType.TabItemControl}
_LIST_ITEMS = {
    ControlType.ListItemControl,
    ControlType.MenuItemControl,
    ControlType.TreeItemControl,
    ControlType.DataItemControl,
}


class PressError(RuntimeError):
    """The control was not pressed, or the app reported a failure."""

    #: Whether the app was asked to do it, so that doing it another way could do it twice.
    touched = False


class NotStarted(PressError):
    """Raised while pressing, before anything was changed."""


class NotAsked(PressError):
    """This would press something that the user has to allow first."""


@dataclass(frozen=True)
class Target:
    """What to press: a point in a window, a name in it, or both."""

    window: int
    point: tuple[int, int] | None = None
    name: str = ""


@dataclass(frozen=True)
class Found:
    """The control that is about to be pressed."""

    name: str
    control_type: str
    point: tuple[int, int]
    action: str


@dataclass(frozen=True)
class Outcome:
    """What happened. ``answered`` is False when the app has not replied yet."""

    found: Found
    answered: bool = True
    state: str = ""


def choose_action(control_type: int, available: set[str], default_action: str = "") -> str | None:
    """Pick how to press a control of this type, or None when that isn't possible."""
    if control_type in _NEVER:
        return None
    for action in _ORDER.get(control_type, _USUAL_ORDER):
        if action in available:
            return action
    if default_action and control_type in _DEFAULT_ACTION_TYPES:
        return _DEFAULT
    return None


def names_agree(expected: str, actual: str) -> bool:
    """Return whether a control can still be the one a capture named.

    A capture can take the name from a control's text, or cut it short, so one
    name may hold the other. A control without a name can't contradict it.
    """
    wanted, found = normalize_text(expected).strip(), normalize_text(actual).strip()
    return not wanted or not found or wanted in found or found in wanted


def _explain(error: BaseException) -> str:
    if isinstance(error, PressError):
        return str(error)
    if (isinstance(error, COMError) and error.hresult == _E_ACCESSDENIED) or (
        isinstance(error, pywintypes.error) and error.winerror == _ERROR_ACCESS_DENIED
    ):
        return "Windows denied access. The app may be running as administrator."
    detail = error.text if isinstance(error, COMError) and error.text else type(error).__name__
    return f"The app did not allow it or did not answer ({detail})."


def is_page_window(window: int) -> bool:
    """Return whether Chromium draws the window: a browser or an Electron app."""
    return win32gui.GetClassName(window).startswith("Chrome_WidgetWin")


class Finder:
    """Reads one window. Lives and dies on the thread of its press."""

    cannot = "No control there can be pressed in the background. Use Click for this one."
    cannot_named = "No control named '{name}' in that window can be pressed in the background."
    extra_properties: tuple[int, ...] = ()
    #: Types that take a click themselves. Where one is on top, what is around it is not pressed.
    own_clicks: frozenset[int] = frozenset()

    def __init__(self, window: int, deadline: float) -> None:
        from winaloftlive.uia.core import _AutomationClient

        self.window = window
        # Not the shared instance: that one belongs to the UIA worker thread.
        automation = _AutomationClient()
        self.core = automation.UIAutomationCore
        self.client = automation.IUIAutomation
        try:
            # On by default: every pattern call would first bring the app to the front.
            self.client.AutoSetFocus = False
        except AttributeError, COMError:
            pass  # Before Windows 8.
        self.deadline = deadline
        self.left = _MAX_ELEMENTS
        self.cache = self.client.CreateCacheRequest()
        for property_id in (
            PropertyId.NameProperty,
            PropertyId.ControlTypeProperty,
            PropertyId.LocalizedControlTypeProperty,
            PropertyId.BoundingRectangleProperty,
            PropertyId.IsEnabledProperty,
            PropertyId.IsOffscreenProperty,
            PropertyId.NativeWindowHandleProperty,
            PropertyId.IsScrollItemPatternAvailableProperty,
            _LEGACY_DEFAULT_ACTION,
            *_AVAILABLE.values(),
            *self.extra_properties,
        ):
            self.cache.AddProperty(int(property_id))
        self.root = self.client.ElementFromHandleBuildCache(ctypes.c_void_p(window), self.cache)
        if not self.root:
            raise PressError("The window has closed.")

    def _check_time(self) -> None:
        if self.left <= 0 or monotonic() >= self.deadline:
            raise PressError("The window has too much in it to find the control in time.")

    def action(self, element: Any) -> str | None:
        available = {
            action
            for action, property_id in _AVAILABLE.items()
            if element.GetCachedPropertyValue(int(property_id)) is True
        }
        default_action = element.GetCachedPropertyValue(_LEGACY_DEFAULT_ACTION)
        return choose_action(
            element.CachedControlType,
            available,
            default_action if isinstance(default_action, str) else "",
        )

    def refresh(self, element: Any) -> None:
        """Make a covered page report what it holds now.

        Chrome puts that off while nobody can see the page. Being asked to scroll to
        something that is in view already makes it catch up.
        """
        if not is_page_window(self.window):
            return
        try:
            element.GetCurrentPattern(int(PatternId.ScrollItemPattern)).QueryInterface(
                self.core.IUIAutomationScrollItemPattern
            ).ScrollIntoView()
        except COMError, ValueError:
            return  # It is gone, or can't scroll. Reading it will tell.
        sleep(_REFRESH_SECONDS)

    def _children(self, element: Any) -> Iterator[Any]:
        found = element.FindAllBuildCache(
            int(TreeScope.TreeScope_Children), self.client.ControlViewCondition, self.cache
        )
        for index in range(found.Length if found else 0):
            self.left -= 1
            yield found.GetElement(index)

    def at_point(self, x: int, y: int, name: str) -> Any:
        """Find the control at a point, also when another window covers it."""
        best: tuple[tuple[bool, int], Any] | None = None
        other = ""
        on_top = -1

        def visit(element: Any, depth: int) -> None:
            nonlocal best, other, on_top
            self._check_time()
            for child in self._children(element):
                box = child.CachedBoundingRectangle
                empty = box.right <= box.left or box.bottom <= box.top
                if not empty and not (box.left <= x < box.right and box.top <= y < box.bottom):
                    continue
                visible = not empty and not child.CachedIsOffscreen
                if visible and child.CachedControlType in self.own_clicks:
                    on_top = max(on_top, depth)
                if visible and self.action(child):
                    if names_agree(name, child.CachedName or ""):
                        same = bool(name) and normalize_text(child.CachedName) == normalize_text(
                            name
                        )
                        rank = (same, depth)
                        if best is None or rank >= best[0]:
                            best = (rank, child)
                    else:
                        other = child.CachedName
                if depth < _MAX_DEPTH:
                    visit(child, depth + 1)

        visit(self.root, 0)
        if on_top > (best[0][1] if best else -1):
            raise PressError(self.cannot)
        if best is not None:
            return best[1]
        element = self._outside_parent(x, y, name)
        if element is not None:
            return element
        if other:
            raise PressError(
                f"The screen has changed: '{other}' is there now, not '{name}'. "
                "Take a new Snapshot."
            )
        raise PressError(self.cannot)

    def _outside_parent(self, x: int, y: int, name: str) -> Any:
        """Find the smallest control at a point, wherever its parents are.

        On a web page, an element can lie outside the one that contains it. Items of a
        list are left out: those of a closed list report places where nothing is.
        """
        matches = self.root.FindAllBuildCache(
            int(TreeScope.TreeScope_Descendants), self.client.ControlViewCondition, self.cache
        )
        best = None
        for index in range(matches.Length if matches else 0):
            element = matches.GetElement(index)
            box = element.CachedBoundingRectangle
            if (
                element.CachedControlType not in _LIST_ITEMS
                and box.left <= x < box.right
                and box.top <= y < box.bottom
                and not element.CachedIsOffscreen
                and self.action(element)
                and names_agree(name, element.CachedName or "")
            ):
                size = (box.right - box.left) * (box.bottom - box.top)
                if best is None or size <= best[0]:
                    best = (size, element)
        return best[1] if best else None

    def by_name(self, name: str) -> Any:
        """Find the only control with this name."""
        # The same words can be on a button and on the text in it.
        condition = self.client.CreatePropertyConditionEx(
            int(PropertyId.NameProperty), name, _IGNORE_CASE
        )
        matches = self.root.FindAllBuildCache(
            int(TreeScope.TreeScope_Descendants), condition, self.cache
        )
        walker = self.client.ControlViewWalker
        found: list[Any] = []
        hidden: list[Any] = []
        parents: list[Any] = []
        for index in range(matches.Length if matches else 0):
            element = matches.GetElement(index)
            for steps in range(_MAX_PARENTS + 1):
                self.left -= 1
                self._check_time()
                if self.action(element):
                    known = found if steps == 0 else parents
                    if element.CachedIsOffscreen:
                        known = hidden
                    if not any(self.client.CompareElements(element, other) for other in known):
                        known.append(element)
                    break
                element = walker.GetParentElementBuildCache(element, self.cache)
                if not element or self.client.CompareElements(element, self.root):
                    break
        # The text beside a checkbox leads to a parent of both. The checkbox itself wins.
        found = found or parents
        if not found and len(hidden) == 1:
            found = [self._scroll_to(hidden[0])]
        if not found or found[0] is None:
            raise PressError(self.cannot_named.format(name=name))
        if len(found) > 1:
            points = ", ".join("({},{})".format(*_center(element)) for element in found[:10])
            raise PressError(
                f"{len(found)} controls are named '{name}', at {points}. Pass loc for the right one."
            )
        return found[0]

    def _scroll_to(self, element: Any) -> Any:
        """Scroll a control into view. Returns None if it stays out of sight."""
        if (
            element.GetCachedPropertyValue(int(PropertyId.IsScrollItemPatternAvailableProperty))
            is not True
        ):
            return None
        element.GetCurrentPattern(int(PatternId.ScrollItemPattern)).QueryInterface(
            self.core.IUIAutomationScrollItemPattern
        ).ScrollIntoView()
        sleep(_SETTLE_SECONDS * 2)
        element = element.BuildUpdatedCache(self.cache)
        return None if element.CachedIsOffscreen else element

    def press(self, element: Any, action: str) -> str:
        """Press the control. Returns its new state where it has one."""
        core = self.core
        button = _native_button(element.CachedNativeWindowHandle)
        if button:
            # Asked through UI Automation, one that opens a dialog blocks every other UI
            # Automation call to its app until the dialog has closed. A message doesn't.
            win32gui.PostMessage(button, win32con.BM_CLICK, 0, 0)
            if action != _TOGGLE:
                return ""
            sleep(_SETTLE_SECONDS)
            return _TOGGLE_STATES.get(
                element.GetCurrentPropertyValue(int(PropertyId.ToggleToggleStateProperty)), ""
            )

        def pattern(pattern_id: int, interface: Any) -> Any:
            return element.GetCurrentPattern(int(pattern_id)).QueryInterface(interface)

        if action == _INVOKE:
            pattern(PatternId.InvokePattern, core.IUIAutomationInvokePattern).Invoke()
        elif action == _TOGGLE:
            toggle = pattern(PatternId.TogglePattern, core.IUIAutomationTogglePattern)
            toggle.Toggle()
            sleep(_SETTLE_SECONDS)
            self.refresh(element)
            return _TOGGLE_STATES.get(toggle.CurrentToggleState, "")
        elif action == _SELECT:
            item = pattern(PatternId.SelectionItemPattern, core.IUIAutomationSelectionItemPattern)
            item.Select()
            sleep(_SETTLE_SECONDS)
            self.refresh(element)
            return "selected" if item.CurrentIsSelected else "not selected"
        elif action == _EXPAND:
            expand = pattern(
                PatternId.ExpandCollapsePattern, core.IUIAutomationExpandCollapsePattern
            )
            if expand.CurrentExpandCollapseState == 0:
                expand.Expand()
            else:
                expand.Collapse()
            sleep(_SETTLE_SECONDS)
            self.refresh(element)
            return "collapsed" if expand.CurrentExpandCollapseState == 0 else "expanded"
        else:
            pattern(
                PatternId.LegacyIAccessiblePattern, core.IUIAutomationLegacyIAccessiblePattern
            ).DoDefaultAction()
        return ""


def _native_button(handle: int | None) -> int | None:
    """Return the handle if it is a standard Windows button, which takes BM_CLICK."""
    if not handle:
        return None
    try:
        name = win32gui.GetClassName(handle).casefold()
    except pywintypes.error:
        return None
    return handle if name == "button" or name.startswith("windowsforms10.button.") else None


def _center(element: Any) -> tuple[int, int]:
    box = element.CachedBoundingRectangle
    return (box.left + box.right) // 2, (box.top + box.bottom) // 2


@dataclass
class _Press:
    """Hands one press back and forth between the caller and its thread."""

    target: Target
    open_window: Callable[[int, float], Finder] = Finder
    lock: threading.Lock = field(default_factory=threading.Lock)
    located: threading.Event = field(default_factory=threading.Event)
    go: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    cancelled: bool = False
    handed_over: bool = False
    found: Found | None = None
    state: str = ""
    error: str = ""
    started: bool = True

    def cancel(self) -> bool:
        """Give up. Returns False when the app has the press already."""
        with self.lock:
            if self.handed_over:
                return False
            self.cancelled = True
        self.go.set()
        return True

    def run(self) -> None:
        try:
            # Multithreaded, so that no message loop is needed. It's left initialized:
            # comtypes may release a pointer after this thread has ended.
            ctypes.windll.ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
            self._work()
        except BaseException as error:
            # Keep the words only. A traceback would keep COM pointers alive.
            self.error = _explain(error)
            self.started = not isinstance(error, NotStarted)
        finally:
            self.located.set()
            self.done.set()

    def _work(self) -> None:
        target = self.target
        finder = self.open_window(target.window, monotonic() + LOCATE_SECONDS)
        if target.point is not None:
            element = finder.at_point(*target.point, target.name)
            point = target.point
        else:
            element = finder.by_name(target.name)
            box = element.CachedBoundingRectangle
            if box.right <= box.left or box.bottom <= box.top:
                raise PressError(
                    f"'{element.CachedName}' has no place on the page yet. A browser pauses a "
                    "page that is fully covered: let a part of its window show, or bring it to "
                    "the front with the App tool."
                )
            point = _center(element)
        if not element.CachedIsEnabled:
            raise PressError(f"'{element.CachedName}' is disabled.")
        action = finder.action(element)
        name = element.CachedName or ""
        self.found = Found(name, element.CachedLocalizedControlType or "control", point, action)
        self.located.set()

        self.go.wait()
        if self.cancelled:
            return
        current = element.BuildUpdatedCache(finder.cache)
        if (
            (current.CachedName or "") != name
            or not current.CachedIsEnabled
            or finder.action(current) != action
        ):
            raise PressError(f"'{name}' changed before it was pressed. Take a new Snapshot.")
        with self.lock:
            if self.cancelled:
                return
            self.handed_over = True
        self.state = finder.press(current, action)


def press(
    target: Target,
    before: Callable[[Found], None] | None = None,
    open_window: Callable[[int, float], Finder] = Finder,
    answer_seconds: float | None = None,
) -> Outcome:
    """Press a control in the background.

    Args:
        target: The window and the control in it.
        before: Called with the control that was found, before it is pressed.
            Nothing is pressed if it raises.
        open_window: Makes the finder, which decides what counts as a control and
            what pressing it does.
        answer_seconds: How long the app gets to answer. Without it, that depends on whether
            the answer says anything, such as the new state of a checkbox.

    Raises:
        PressError: If nothing was pressed, or if the app reported a failure.
    """
    job = _Press(target, open_window)
    threading.Thread(target=job.run, name="winaloftlive-press", daemon=True).start()
    if not job.located.wait(LOCATE_SECONDS + 2) and job.cancel():
        raise PressError("The app did not answer in time. Nothing was done.")
    if job.found is None:
        raise PressError(job.error or "The control was not found. Nothing was done.")
    try:
        if before is not None:
            before(job.found)
    except BaseException:
        job.cancel()
        raise
    job.go.set()
    last = ANSWER_SECONDS
    if answer_seconds is None:
        if job.found.action in (_INVOKE, _DEFAULT):
            last = min(PATIENCE_SECONDS, ANSWER_SECONDS)
        answer_seconds = last
    if not job.done.wait(answer_seconds):
        # Either the app is busy with the press, or it does not answer the last check.
        if not job.handed_over and not job.done.wait(_RECHECK_SECONDS) and job.cancel():
            raise PressError("The app stopped answering. Nothing was done.")
        if not job.done.wait(last):
            return Outcome(job.found, answered=False)
    if job.error:
        if job.handed_over and job.started:
            problem = PressError(
                f"The app was asked to do it, but there was a problem: {job.error} "
                "Check the screen before trying again."
            )
            problem.touched = True
            raise problem
        raise PressError(f"{job.error} Nothing was done.")
    return Outcome(job.found, state=job.state)


def locate(target: Target) -> Found:
    """Find a control without pressing it.

    Raises:
        PressError: If there is none.
    """
    job = _Press(target)
    threading.Thread(target=job.run, name="winaloftlive-locate", daemon=True).start()
    job.located.wait(LOCATE_SECONDS + 2)
    job.cancel()
    if job.found is None:
        raise PressError(job.error or "The control was not found.")
    return job.found


def pressable_at(x: int, y: int) -> tuple[str, str]:
    """Return the name and type of what a mouse click would press.

    The point can be on the text or the picture in a button, so its parents count too.
    Call it on the UI Automation thread.
    """
    from winaloftlive.uia import ControlFromPoint

    control = ControlFromPoint(x, y)
    inner = (control.Name, control.ControlTypeName) if control else ("", "")
    for _ in range(_MAX_PARENTS + 1):
        if not control:
            break
        if control.ControlType in _PRESSED:
            return control.Name or inner[0], control.ControlTypeName
        control = control.GetParentControl()
    return inner


def resolve_window(title: str) -> int:
    """Return the front-most window whose title holds *title*.

    Raises:
        PressError: If no window matches, or if several different ones do.
    """
    from winaloftlive.desktop.window_list import list_windows
    from winaloftlive.tree.host_process import is_host_window

    wanted = normalize_window_title(title).strip()
    if not wanted:
        raise PressError("window_name must not be empty.")
    matches = [
        window
        for window in list_windows()
        if wanted in normalize_window_title(window.title) and not is_host_window(window.handle)
    ]
    exact = [w for w in matches if normalize_window_title(w.title).strip() == wanted]
    matches = exact or matches
    if not matches:
        raise PressError(f"No open window has '{title}' in its title.")
    if len({window.title for window in matches}) > 1:
        titles = ", ".join(f"'{window.title}'" for window in matches[:10])
        raise PressError(f"Several windows match '{title}': {titles}. Pass a longer title.")
    return matches[0].handle


def window_at(x: int, y: int) -> int:
    """Return the window that is visible at a point."""
    handle = root_window_at(x, y)
    if not handle:
        raise PressError(f"There is no window at ({x},{y}).")
    return handle


def check_window(handle: int) -> None:
    """Refuse a window that can't be pressed in, or that must be left alone.

    Raises:
        PressError: With the reason.
    """
    from winaloftlive.tree.host_process import is_host_window
    from winaloftlive.tree.service import _excluded_process_names, _window_process_name

    if not win32gui.IsWindow(handle):
        raise PressError("The window has closed. Take a new Snapshot.")
    if is_host_window(handle):
        raise PressError("That window is the WinAloftLive bar.")
    excluded = _excluded_process_names()
    if excluded and (_window_process_name(handle) or "").casefold() in excluded:
        raise PressError("That app is excluded with WINALOFTLIVE_EXCLUDE_PROCESSES.")
    if win32gui.IsIconic(handle):
        raise PressError("The window is minimized. Open it with the App tool first.")
    if not win32gui.IsWindowEnabled(handle):
        popup = win32gui.GetWindow(handle, win32con.GW_ENABLEDPOPUP)
        title = win32gui.GetWindowText(popup) if popup and popup != handle else ""
        dialog = f"the dialog '{title}'" if title else "an open dialog"
        raise PressError(f"The window is waiting for {dialog}. Press a button there instead.")
