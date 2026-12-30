"""Pictures of the screen for the live stream."""

from __future__ import annotations

import base64
import io
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property

import numpy as np
import win32api
import win32con
import win32gui
from PIL import Image, ImageDraw

from winaloftlive.desktop import screenshot
from winaloftlive.desktop.window_list import belongs_to, seen_bounds
from winaloftlive.live.check import Windows, windows_now
from winaloftlive.uia import Rect

#: Gemini scales larger pictures down anyway.
MAX_SIDE = 1536
JPEG_QUALITY = 78
#: Mean brightness change (0-255) in any tile that counts as "something changed".
_CHANGE = 3.0
#: Width of the copy that shows whether the place of a click has changed.
_GRAY_WIDTH = 960
#: How long a grab looks for a newer frame. Every grab here comes some time after the input that
#: changed the screen, so a frame with the change is there already.
_FRAME_WAIT = 0.04
#: What the user does not want to show.
_HIDDEN = (58, 58, 58)


def draw_pointer(image: Image.Image, x: int, y: int) -> None:
    """Captures leave the mouse pointer out, but people point with it."""
    shape = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
    ImageDraw.Draw(image).polygon(
        [(x + dx, y + dy) for dx, dy in shape], fill="white", outline="black"
    )


@dataclass(frozen=True)
class Frame:
    """One picture of one display."""

    #: The encoded picture. Empty if ``image`` is there to be encoded when it is sent.
    jpeg: bytes
    rect: tuple[int, int, int, int]
    tiles: np.ndarray = field(repr=False, compare=False)
    #: The picture in gray and without the mouse pointer.
    gray: np.ndarray | None = field(default=None, repr=False, compare=False)
    #: The windows on the screen at that moment, front to back.
    windows: Windows = field(default=(), repr=False, compare=False)
    #: The picture itself. Two frames share it when not a single pixel changed.
    image: Image.Image | None = field(default=None, repr=False, compare=False)

    @cached_property
    def data(self) -> str:
        """The JPEG in base64. Most frames are only compared, so it is made on first use."""
        jpeg = self.jpeg
        if self.image is not None:
            image = self.image.copy()
            image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=JPEG_QUALITY)
            jpeg = buffer.getvalue()
        return base64.b64encode(jpeg).decode("ascii")

    def is_same_picture(self, other: Frame | None) -> bool:
        """Return whether both show exactly the same pixels, unlike ``looks_like``."""
        return (
            other is not None
            and self.image is not None
            and self.image is other.image
            and self.rect == other.rect
        )

    def at(self, windows: Windows) -> Frame:
        """Return this picture with the windows of another moment."""
        if windows == self.windows:
            return self
        frame = replace(self, windows=windows)
        if "data" in self.__dict__:
            frame.__dict__["data"] = self.data
        return frame

    def to_pixels(self, x: float, y: float) -> list[int]:
        """Turn a position on the 0-1000 grid into screen pixels.

        Raises:
            ValueError: The position is outside of the grid.
        """
        if not (0 <= x <= 1000 and 0 <= y <= 1000):
            raise ValueError(f"({x}, {y}) is off the screen. x and y go from 0 to 1000.")
        left, top, right, bottom = self.rect
        return [
            left + min(round(x / 1000 * (right - left)), right - left - 1),
            top + min(round(y / 1000 * (bottom - top)), bottom - top - 1),
        ]

    def looks_like(self, other: Frame | None) -> bool:
        """Return whether both show the same thing, give or take a blinking caret."""
        return (
            other is not None
            and self.rect == other.rect
            and float(np.abs(self.tiles - other.tiles).max()) < _CHANGE
        )


def _gray(image: Image.Image) -> np.ndarray:
    height = max(1, round(image.height * _GRAY_WIDTH / image.width))
    return np.asarray(image.convert("L").resize((_GRAY_WIDTH, height), Image.Resampling.BOX))


def _tiles(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L").resize((96, 54), Image.Resampling.BOX), dtype=np.float32)


def shown_part(windows: Windows, front: int, rect: tuple[int, int, int, int]) -> np.ndarray:
    """Return which pixels of a display belong to the window in front.

    Args:
        windows: All windows, front to back.
        front: The window that the user works in.
        rect: The bounds of the display.
    """
    left, top, right, bottom = rect
    shown = np.zeros((bottom - top, right - left), dtype=bool)
    for handle, place in reversed(windows):
        mine = belongs_to(handle, front)
        x1, y1, x2, y2 = seen_bounds(handle) if mine else place
        shown[max(0, y1 - top) : max(0, y2 - top), max(0, x1 - left) : max(0, x2 - left)] = mine
    return shown


class Camera:
    """Takes pictures of the display that the user works on."""

    def __init__(
        self,
        work_window: Callable[[], int] = win32gui.GetForegroundWindow,
        one_window: Callable[[], bool] = lambda: False,
    ) -> None:
        self._work_window = work_window
        self._one_window = one_window
        #: The pixels, the pointer and the frame of the last grab.
        self._last: tuple[np.ndarray, tuple[int, int], Frame] | None = None

    def display(self) -> tuple[int, int, int, int]:
        """Return the bounds of the display with the active window."""
        window = self._work_window()
        if window and win32gui.IsWindow(window) and not win32gui.IsIconic(window):
            monitor = win32api.MonitorFromWindow(window, win32con.MONITOR_DEFAULTTONEAREST)
        else:
            monitor = win32api.MonitorFromPoint(
                win32api.GetCursorPos(), win32con.MONITOR_DEFAULTTONEAREST
            )
        return tuple(win32api.GetMonitorInfo(monitor)["Monitor"])

    def grab(self) -> Frame:
        """Take one picture now."""
        rect = self.display()
        only, front = self._one_window(), self._work_window()
        windows = windows_now()
        image, _ = screenshot.capture(Rect(*rect), wait=_FRAME_WAIT)
        image = image.convert("RGB")
        if only:
            # A window can come up while the picture is taken, so look again afterwards.
            shown = shown_part(windows, front, rect) & shown_part(windows_now(), front, rect)
            pixels = np.array(image)
            pixels[~shown[: pixels.shape[0], : pixels.shape[1]]] = _HIDDEN
            image = Image.fromarray(pixels)
        x, y = win32api.GetCursorPos()
        pixels, last = np.asarray(image), self._last
        if (
            last and last[1] == (x, y) and last[2].rect == rect
            and np.array_equal(last[0], pixels)
        ):  # fmt: skip
            return last[2].at(windows)
        gray = _gray(image)
        image = image.copy()  # ``pixels`` must stay as it was captured.
        if rect[0] <= x < rect[2] and rect[1] <= y < rect[3]:
            draw_pointer(image, x - rect[0], y - rect[1])
        frame = Frame(b"", rect, _tiles(image), gray, windows, image)
        self._last = pixels, (x, y), frame
        return frame

    def after_click(self, before: Frame, longest: float = 1.2, pause: float = 0.1) -> Frame:
        """Wait until the screen differs from ``before`` and is still again.

        Returns:
            The new picture. It looks like ``before`` if nothing happened in time.
        """
        deadline = time.monotonic() + longest
        while True:
            time.sleep(pause)
            frame = self.grab()
            if not frame.looks_like(before):
                return self.settled(first=frame)
            if time.monotonic() >= deadline:
                return frame

    def settled(
        self, longest: float = 1.6, pause: float = 0.18, first: Frame | None = None
    ) -> Frame:
        """Wait until the screen stops moving, then return the picture.

        Args:
            longest: Give up after this many seconds.
            pause: Seconds between two pictures.
            first: A picture taken just now, to compare with.
        """
        deadline = time.monotonic() + longest
        if first is None:
            time.sleep(pause)
            frame = self.grab()
        else:
            # It can show only the pressed button, so give what follows a little longer.
            time.sleep(pause / 2)
            frame = first
        while time.monotonic() < deadline:
            time.sleep(pause)
            latest = self.grab()
            if latest.looks_like(frame):
                return latest
            frame = latest
        return frame
