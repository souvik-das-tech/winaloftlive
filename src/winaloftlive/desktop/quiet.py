"""Does what a click, a wheel or typing would do, without the user's mouse.

``Click``, ``Type`` and ``Scroll`` try this first. Whatever an app does not offer raises a
``PressError`` whose ``touched`` is False, and then the real mouse does it.
"""

from __future__ import annotations

from time import monotonic, sleep
from typing import Any

import win32gui
from comtypes import COMError

from winaloftlive.desktop.background_press import (
    _DEFAULT,
    _INVOKE,
    _LIST_ITEMS,
    _SELECT,
    Finder,
    NotStarted,
)
from winaloftlive.desktop.background_type import PAGE, TextFinder
from winaloftlive.uia.enums import ControlType, PatternId, PropertyId

#: The real mouse is quicker than a longer search.
SEARCH_SECONDS = 4.0
#: Pages make buttons out of plain boxes. A higher one is more than a button.
MAX_BUTTON_HEIGHT = 100
_CONTAINERS = frozenset({ControlType.GroupControl, ControlType.CustomControl})
_FOCUS, _SCROLL = "focus", "scroll"
_NO_SCROLL = -1.0
_GLIDE_SECONDS = 1.0
#: A wheel step moves about a tenth of what is visible.
_WHEEL_PART = 0.1


def _in_front(window: int) -> bool:
    return win32gui.GetForegroundWindow() == window


def _take_focus(element: Any) -> bool:
    """Put the keyboard focus on a control of the window in front, for the keys that follow."""
    try:
        element.SetFocus()
        sleep(0.05)
        return bool(element.CurrentHasKeyboardFocus)
    except COMError, ValueError:
        return False


class ClickFinder(Finder):
    """Presses what a single click would press, and puts the cursor into text boxes."""

    # A click on these depends on the exact place, or is not a press of what is around them.
    own_clicks = frozenset(
        {
            ControlType.EditControl,
            ControlType.SliderControl,
            ControlType.SpinnerControl,
            ControlType.ScrollBarControl,
        }
    )

    def __init__(self, window: int, deadline: float) -> None:
        super().__init__(window, min(deadline, monotonic() + SEARCH_SECONDS))

    def action(self, element: Any) -> str | None:
        if element.CachedControlType == ControlType.EditControl and _in_front(self.window):
            return _FOCUS
        if element.CachedControlType in _CONTAINERS:
            box = element.CachedBoundingRectangle
            if box.bottom - box.top > MAX_BUTTON_HEIGHT:
                return None  # A video or a card: what a click does depends on the place.
        return super().action(element)

    def press(self, element: Any, action: str) -> str:
        if action == _FOCUS:
            if not _take_focus(element):
                raise NotStarted("The box did not take the cursor.")
            return "focused"
        state = super().press(element, action)
        if action == _SELECT and _in_front(self.window):
            _take_focus(element)
        return state


class OpenFinder(ClickFinder):
    """Opens a file, folder or icon, as a double click does."""

    own_clicks = frozenset()

    def action(self, element: Any) -> str | None:
        if element.CachedControlType not in _LIST_ITEMS:
            return None
        if (
            element.GetCachedPropertyValue(int(PropertyId.IsInvokePatternAvailableProperty))
            is True
        ):
            return _INVOKE
        default = element.GetCachedPropertyValue(
            int(PropertyId.LegacyIAccessibleDefaultActionProperty)
        )
        return _DEFAULT if str(default).casefold() == "double click" else None


class WriteFinder(TextFinder):
    """Types into a box, and leaves the cursor there when its window is in front."""

    def __init__(self, window: int, deadline: float, **how: Any) -> None:
        super().__init__(window, min(deadline, monotonic() + SEARCH_SECONDS), **how)

    def _type(self, element: Any, action: str) -> str:
        if (
            element.CachedControlType == ControlType.DocumentControl
            and not self.clear
            and self._value(element).strip()
        ):
            raise NotStarted("The text belongs at the place of the click.")
        state = super()._type(element, action)
        if action != PAGE and not self.press_enter and _in_front(self.window):
            _take_focus(element)
        return state


class ScrollFinder(Finder):
    """Scrolls the innermost area at a point."""

    cannot = "Nothing there can be scrolled in the background."
    extra_properties = (
        PropertyId.IsScrollPatternAvailableProperty,
        PropertyId.ScrollVerticallyScrollableProperty,
        PropertyId.ScrollHorizontallyScrollableProperty,
    )

    def __init__(self, window: int, deadline: float, *, across: bool, steps: int) -> None:
        super().__init__(window, min(deadline, monotonic() + SEARCH_SECONDS))
        self.across, self.steps = across, steps

    def action(self, element: Any) -> str | None:
        scrollable = (
            PropertyId.ScrollHorizontallyScrollableProperty
            if self.across
            else PropertyId.ScrollVerticallyScrollableProperty
        )
        needed = (PropertyId.IsScrollPatternAvailableProperty, scrollable)
        found = all(element.GetCachedPropertyValue(int(item)) is True for item in needed)
        return _SCROLL if found else None

    def press(self, element: Any, action: str) -> str:
        pattern = element.GetCurrentPattern(int(PatternId.ScrollPattern)).QueryInterface(
            self.core.IUIAutomationScrollPattern
        )

        def place() -> float:
            return (
                pattern.CurrentHorizontalScrollPercent
                if self.across
                else pattern.CurrentVerticalScrollPercent
            )

        size = pattern.CurrentHorizontalViewSize if self.across else pattern.CurrentVerticalViewSize
        start = place()
        if start < 0 or not 0 < size < 100:
            raise NotStarted("The area does not say where it is.")
        goal = start + self.steps * _WHEEL_PART * size / (100 - size) * 100
        goal = min(100.0, max(0.0, goal))
        if abs(goal - start) < 0.01:
            return f"at the {'end' if self.steps > 0 else 'start'} already"
        pattern.SetScrollPercent(*((goal, _NO_SCROLL) if self.across else (_NO_SCROLL, goal)))
        # Pages glide to the new place, and some start late.
        end = monotonic() + _GLIDE_SECONDS
        while abs(place() - goal) > 0.5 and monotonic() < end:
            sleep(0.05)
        now = place()
        if abs(now - start) < 0.01:
            raise NotStarted("The area did not move.")
        return f"at {now:.0f}%"
