"""Compares the picture that Gemini decided on with the screen right before and after a click."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

import numpy as np
import win32con
import win32gui
import win32process

if TYPE_CHECKING:
    from winaloftlive.live.screen import Frame

Windows = tuple[tuple[int, tuple[int, int, int, int]], ...]

#: Screen pixels on each side of the point that have to look the same.
_REACH = 28
#: Mean brightness change (0-255) there, without a change of all of it such as a hover color.
_DETAIL = 9.0
#: Change of all of it that is more than a hover color.
_WHOLE = 60.0
#: What the tools say when the app itself confirmed the click.
_CONFIRMED = re.compile(r"\bIt is now [^.]+\.|\bAnother window is in front now\b")


def windows_now() -> Windows:
    """Return the visible windows of other apps, front to back, with their places."""
    from winaloftlive.desktop.window_list import _enumerate_handles, _is_cloaked

    found = []
    for handle in _enumerate_handles():
        try:
            if not win32gui.IsWindowVisible(handle) or win32gui.IsIconic(handle):
                continue
            # Clicks go through these, and the bar and the pointer are never in the picture.
            if win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE) & win32con.WS_EX_TRANSPARENT:
                continue
            if win32process.GetWindowThreadProcessId(handle)[1] == os.getpid():
                continue
            if not _is_cloaked(handle):
                found.append((handle, tuple(win32gui.GetWindowRect(handle))))
        except win32gui.error:
            continue  # It has just closed.
    return tuple(found)


def window_at(windows: Windows, x: int, y: int) -> int:
    """Return the front-most of these windows at a point, or 0."""
    for handle, (left, top, right, bottom) in windows:
        if left <= x < right and top <= y < bottom:
            return handle
    return 0


def _patch(frame: Frame, x: int, y: int) -> np.ndarray | None:
    left, top, right, bottom = frame.rect
    if frame.gray is None or not (left <= x < right and top <= y < bottom):
        return None
    height, width = frame.gray.shape
    across, down = width / (right - left), height / (bottom - top)
    column, row = int((x - left) * across), int((y - top) * down)
    wide, high = max(2, round(_REACH * across)), max(2, round(_REACH * down))
    return frame.gray[
        max(0, row - high) : row + high + 1, max(0, column - wide) : column + wide + 1
    ].astype(np.float32)


def same_window(seen: Frame, now: Frame, x: int, y: int) -> bool:
    """Return whether the window at a point is still the one in the picture."""
    return window_at(seen.windows, x, y) == window_at(now.windows, x, y)


def same_place(seen: Frame, now: Frame, x: int, y: int) -> bool:
    """Return whether a point still looks as it did, give or take a hover color."""
    if seen.rect != now.rect:
        return True  # Another display was filmed. Only the windows can be compared.
    before, after = _patch(seen, x, y), _patch(now, x, y)
    if before is None or after is None or before.shape != after.shape:
        return True
    change = after - before
    whole = float(np.median(change))
    return abs(whole) < _WHOLE and float(np.abs(change - whole).mean()) < _DETAIL


def confirmed(output: str) -> bool:
    """Return whether a result shows that the click worked, whatever the picture shows."""
    return bool(_CONFIRMED.search(output))
