"""Keep WinAloftLive's own bar out of UI Automation and out of window lists.

The model must never see or press the bar that shows it to the user, and UI Automation calls
from this process into its own windows could deadlock with the thread that draws them.
"""

from __future__ import annotations

import os

import win32process

_OWN_PID = os.getpid()

FOCUSED_HOST_WINDOW_NOTE = "Not listed: the focused window is the WinAloftLive bar."


def is_host_window(handle: int) -> bool:
    """Return whether ``handle`` belongs to WinAloftLive itself."""
    try:
        return win32process.GetWindowThreadProcessId(handle)[1] == _OWN_PID
    except Exception:
        return False

