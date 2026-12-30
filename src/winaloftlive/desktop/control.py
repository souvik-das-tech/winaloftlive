"""The Stop gate that every injected mouse and keyboard step passes through.

Pressing Stop must end a long typing run or drag at its next step, not after it. Each input
step asks ``checkpoint_current()`` first, which raises once Stop was pressed. Keys and buttons
that are held down go through the ledger, so they always come back up.
"""

from __future__ import annotations

import contextvars
import threading

from winaloftlive.desktop.control_ledger import InputLedger

# The Stop event of the request that a tool runs for. A cancelled request keeps its own event,
# so a worker that is still busy with it stops even after the next request has begun.
current_stop: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "winaloftlive_stop", default=None
)

#: The user lets Gemini see the window in front only.
only_front: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "winaloftlive_only_front", default=False
)


class ControlBlocked(RuntimeError):
    """The user pressed Stop."""


class Controller:
    """Hands out permission for one input step at a time."""

    def __init__(self) -> None:
        self.input_ledger = InputLedger()

    def checkpoint_current(self) -> None:
        """Raise when the request that this step belongs to was stopped."""
        stop = current_stop.get()
        if stop is not None and stop.is_set():
            raise ControlBlocked("Stopped by the user.")


_controller = Controller()


def get_controller() -> Controller:
    """Return the one controller of this process."""
    return _controller
