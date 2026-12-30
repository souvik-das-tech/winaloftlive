"""A second pointer, element numbers and marks, drawn above every window.

The blue pointer shows where a background press lands while the user keeps the
real mouse. The numbers are the labels of the latest capture, so that the user
can answer "click 12". Both are click-through, take no focus and stay out of
every capture. A failure here is logged and never stops a tool.

One thread owns every window. It starts when there is something to show and ends
when nothing is left.
"""

from collections.abc import Sequence
import contextvars
import ctypes
import logging
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

import win32gui
from PIL import Image, ImageDraw, ImageFilter

from winaloftlive.desktop.overlay_layer import (
    RIPPLE_FRAMES,
    RIPPLE_SIZE,
    Layer,
    load_font,
    premultiplied_bgra,
    pump_messages,
    ripple_frames,
)

logger = logging.getLogger(__name__)

GLIDE_SECONDS = 0.3
SLOW_GLIDE_SECONDS = 1.1
_LINGER_SECONDS = 4.0
_TAP_SECONDS = 0.45
_FRAME_SECONDS = 1 / 60
_IDLE_SECONDS = 0.05
_CHECK_SECONDS = 0.25
_ACK_SECONDS = 1.0
MAX_NUMBERS = 99

_BLUE = (45, 145, 255)
# The arrow in a 32-unit square, with its tip at the origin of the shape.
_ARROW = ((0, 0), (0, 23), (6, 17.5), (10.5, 27), (15, 25), (10.5, 15.8), (18.5, 15.8))
_ARROW_PAD = 12
_ARROW_SIZE = 32

# Private DLL objects: argtypes on ctypes.windll would be process-global.
_shcore = ctypes.WinDLL("shcore")
_shcore.GetDpiForMonitor.argtypes = [
    wintypes.HMONITOR,
    ctypes.c_int,
    ctypes.POINTER(wintypes.UINT),
    ctypes.POINTER(wintypes.UINT),
]
_monitor_user32 = ctypes.WinDLL("user32")
_monitor_user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
_monitor_user32.MonitorFromPoint.restype = wintypes.HMONITOR
_MONITOR_DEFAULTTONEAREST = 2

#: The user wants to follow the pointer.
slow_pointer: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "winaloftlive_slow_pointer", default=False
)

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Badge:
    """One element to number: its label, its box and the window that holds it."""

    number: int
    box: Box
    window: int | None = None

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2


def scale_at(x: int, y: int) -> float:
    """Return the display scale at a point, such as 1.5 for 150%."""
    try:
        monitor = _monitor_user32.MonitorFromPoint(
            wintypes.POINT(int(x), int(y)), _MONITOR_DEFAULTTONEAREST
        )
        dpi_x, dpi_y = wintypes.UINT(), wintypes.UINT()
        if _shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
            return max(1.0, dpi_x.value / 96)
    except Exception:
        logger.debug("could not read the display scale", exc_info=True)
    return 1.0


def _pointer_bitmap(scale: float) -> tuple[int, int, bytes]:
    """Render the pointer. Returns its size, the offset of its tip and the pixels."""
    size, tip = round((_ARROW_SIZE + 2 * _ARROW_PAD) * scale), round(_ARROW_PAD * scale)
    fine = 4  # Supersample, then shrink, for smooth diagonal edges.
    points = [
        ((tip / scale + x) * scale * fine, (tip / scale + y) * scale * fine) for x, y in _ARROW
    ]
    shape = Image.new("L", (size * fine, size * fine))
    ImageDraw.Draw(shape).polygon(points, fill=255)
    outline = Image.new("L", shape.size)
    ImageDraw.Draw(outline).line(
        [*points, points[0], points[1]], fill=255, width=round(2.4 * scale * fine), joint="curve"
    )
    shape = shape.resize((size, size), Image.Resampling.LANCZOS)
    outline = outline.resize((size, size), Image.Resampling.LANCZOS)
    glow = shape.filter(ImageFilter.GaussianBlur(5 * scale)).point(
        lambda a: min(255, a * 2) * 3 // 5
    )

    image = Image.new("RGBA", (size, size), (*_BLUE, 0))
    image.putalpha(glow)
    for color, mask in ((_BLUE, shape), ((255, 255, 255), outline)):
        layer = Image.new("RGBA", (size, size), (*color, 0))
        layer.putalpha(mask)
        image = Image.alpha_composite(image, layer)
    return size, tip, premultiplied_bgra(image, 1.0)


def _overlaps(a: Box, b: Box, gap: int = 0) -> bool:
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def place_numbers(
    badges: Sequence[Badge], bounds: Box, sizes: Sequence[tuple[int, int]]
) -> dict[int, Box]:
    """Choose a place for each number.

    A number goes beside its element where there is room, so that the element's
    text stays readable. Otherwise it covers the element's top left corner. It is
    left out when that would cover another number.

    Adapted from Opensky (MIT, Copyright (c) 2026 Saad Kamal and Opensky contributors);
    see THIRD_PARTY_NOTICES.md.

    Args:
        badges: The elements to number, in order of priority.
        bounds: The area the numbers must stay in.
        sizes: The width and height of each number's badge.

    Returns:
        The box of each placed badge, by number.
    """
    placed: dict[int, Box] = {}
    elements = [badge.box for badge in badges]
    for badge, (width, height) in zip(badges, sizes):
        left, top, right, bottom = badge.box
        middle_x = (left + right - width) // 2
        middle_y = (top + bottom - height) // 2
        beside = (
            (left - width - 3, middle_y),
            (right + 3, middle_y),
            (middle_x, top - height - 3),
            (middle_x, bottom + 3),
        )
        for x, y in beside:
            box = (x, y, x + width, y + height)
            if (
                box[0] >= bounds[0]
                and box[1] >= bounds[1]
                and box[2] <= bounds[2]
                and box[3] <= bounds[3]
                and not any(_overlaps(box, other) for other in elements)
                and not any(_overlaps(box, other, 2) for other in placed.values())
            ):
                placed[badge.number] = box
                break
        else:
            x = max(bounds[0], min(left, bounds[2] - width))
            y = max(bounds[1], min(top, bounds[3] - height))
            box = (x, y, x + width, y + height)
            if not any(_overlaps(box, other, 1) for other in placed.values()):
                placed[badge.number] = box
    return placed


def _numbers_bitmap(badges: Sequence[Badge], bounds: Box) -> tuple[Box, bytes, list[int]] | None:
    """Render the numbers into one bitmap. Returns its box, pixels and the numbers in it."""
    if not badges:
        return None
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    fonts: dict[int, object] = {}
    styles = []
    for badge in badges:
        size = round(13 * scale_at(*badge.center))
        if size not in fonts:
            fonts[size] = load_font("seguisb.ttf", size)
        font = fonts[size]
        width = round(measure.textlength(str(badge.number), font=font)) + size
        styles.append((font, max(width, round(size * 1.6)), round(size * 1.6)))
    placed = place_numbers(badges, bounds, [(width, height) for _, width, height in styles])
    if not placed:
        return None
    left = min(box[0] for box in placed.values()) - 1
    top = min(box[1] for box in placed.values()) - 1
    right = max(box[2] for box in placed.values()) + 1
    bottom = max(box[3] for box in placed.values()) + 1
    image = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for badge, (font, _, _) in zip(badges, styles):
        box = placed.get(badge.number)
        if box is None:
            continue
        x1, y1, x2, y2 = box[0] - left, box[1] - top, box[2] - left, box[3] - top
        draw.rounded_rectangle(
            (x1, y1, x2 - 1, y2 - 1),
            radius=(y2 - y1) // 3,
            fill=(12, 84, 190, 245),
            outline=(255, 255, 255, 255),
            width=1,
        )
        draw.text(
            ((x1 + x2) / 2, (y1 + y2) / 2),
            str(badge.number),
            font=font,
            fill=(255, 255, 255, 255),
            anchor="mm",
        )
    return (left, top, right, bottom), premultiplied_bgra(image, 1.0), sorted(placed)


def root_window_at(x: int, y: int) -> int:
    """Return the top-level window a click at the point would reach, or 0.

    Click-through overlays, such as the ones drawn here, are not hit.
    """
    try:
        return win32gui.GetAncestor(win32gui.WindowFromPoint((int(x), int(y))), 2) or 0
    except Exception:
        return 0


def _ease(progress: float) -> float:
    return 1 - (1 - min(1.0, max(0.0, progress))) ** 3


@dataclass(frozen=True, eq=False)
class _Mark:
    """A picture that points something out, already rendered."""

    box: Box
    pixels: bytes
    until: float


class _Overlay:
    """The desired picture, and the thread that draws it."""

    def __init__(self) -> None:
        self.condition = threading.Condition()
        self.thread: threading.Thread | None = None
        self.version = 0
        self.applied = 0
        # The pointer: where its glide began and ends, and when it goes away.
        self.start_point = self.target = (0, 0)
        self.moved_at = 0.0
        self.glide = GLIDE_SECONDS
        self.pointer_until = 0.0
        self.tap_at: float | None = None
        # The numbers, already rendered.
        self.numbers: tuple[Box, bytes] | None = None
        self.numbers_until = 0.0
        self.watched: tuple[Badge, ...] = ()
        self.marks: tuple[_Mark, ...] = ()

    def position(self, now: float) -> tuple[int, int]:
        """Return where the pointer is on its way to the target."""
        progress = _ease((now - self.moved_at) / self.glide)
        (x1, y1), (x2, y2) = self.start_point, self.target
        return round(x1 + (x2 - x1) * progress), round(y1 + (y2 - y1) * progress)

    def wanted(self, now: float) -> bool:
        return now < self.pointer_until or self.numbers is not None or bool(self.marks)

    def changed_locked(self) -> int:
        """Wake or start the drawing thread; the caller holds the condition."""
        self.version += 1
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(
                target=self._run, name="winaloftlive-pointer", daemon=True
            )
            self.thread.start()
        self.condition.notify_all()
        return self.version

    def wait_applied_locked(self, version: int) -> bool:
        return self.condition.wait_for(
            lambda: self.applied >= version or self.thread is None, timeout=_ACK_SECONDS
        )

    def _run(self) -> None:
        pointer: Layer | None = None
        ring: Layer | None = None
        numbers: Layer | None = None
        drawn_numbers = None
        marks: dict[_Mark, Layer] = {}
        scale = tip = 0.0
        frames: list[bytes] = []
        shown: set[int] = set()
        next_check = 0.0

        def visible(layer: Layer | None, wanted: bool) -> None:
            if layer is None or (id(layer) in shown) is wanted:
                return
            if wanted:
                layer.show()
                shown.add(id(layer))
            else:
                layer.hide()
                shown.discard(id(layer))

        try:
            while True:
                now = time.monotonic()
                with self.condition:
                    if self.numbers is not None and now >= self.numbers_until:
                        self.numbers, self.watched = None, ()
                    self.marks = tuple(mark for mark in self.marks if now < mark.until)
                    if not self.wanted(now):
                        # Decided under the lock, so a new request starts a new thread.
                        self.thread = None
                        self.applied = self.version
                        self.condition.notify_all()
                        return
                    version = self.version
                    has_pointer = now < self.pointer_until
                    x, y = self.position(now)
                    target, tap_at = self.target, self.tap_at
                    wanted_numbers, watched = self.numbers, self.watched
                    wanted_marks = self.marks
                    gliding = has_pointer and now - self.moved_at < self.glide

                if has_pointer:
                    current = scale_at(*target)
                    if pointer is None or current != scale:
                        if pointer is not None:
                            visible(pointer, False)
                            pointer.close()
                        scale = current
                        size, tip, pixels = _pointer_bitmap(scale)
                        pointer = Layer(x - tip, y - tip, size, size, pixels, "pointer")
                    pointer.move(x - tip, y - tip)
                visible(pointer, has_pointer)

                frame = -1
                if tap_at is not None and now >= tap_at:
                    frame = int((now - tap_at) / _TAP_SECONDS * RIPPLE_FRAMES)
                tapping = 0 <= frame < RIPPLE_FRAMES and has_pointer
                if tapping:
                    if ring is None:
                        frames = ripple_frames(_BLUE)
                        ring = Layer(0, 0, RIPPLE_SIZE, RIPPLE_SIZE, frames[0], "tap")
                    ring.draw(
                        frames[frame], target[0] - RIPPLE_SIZE // 2, target[1] - RIPPLE_SIZE // 2
                    )
                visible(ring, tapping)

                if wanted_numbers is not drawn_numbers:
                    if numbers is not None:
                        visible(numbers, False)
                        numbers.close()
                        numbers = None
                    if wanted_numbers is not None:
                        (left, top, right, bottom), pixels = wanted_numbers
                        numbers = Layer(left, top, right - left, bottom - top, pixels, "numbers")
                    drawn_numbers = wanted_numbers
                    next_check = now + _CHECK_SECONDS
                visible(numbers, True)

                for mark in [mark for mark in marks if mark not in wanted_marks]:
                    visible(marks[mark], False)
                    marks.pop(mark).close()
                for mark in wanted_marks:
                    if mark not in marks:
                        left, top, right, bottom = mark.box
                        marks[mark] = Layer(
                            left, top, right - left, bottom - top, mark.pixels, "mark"
                        )
                    visible(marks[mark], True)

                for layer in (pointer, ring, numbers, *marks.values()):
                    if layer is not None:
                        pump_messages(layer.hwnd)

                if watched and now >= next_check:
                    # Numbers over a window that moved, closed or got covered mislead.
                    next_check = now + _CHECK_SECONDS
                    reached = sum(root_window_at(*b.center) == b.window for b in watched)
                    if reached * 2 < len(watched):
                        with self.condition:
                            if self.numbers is wanted_numbers:
                                self.numbers, self.watched = None, ()

                with self.condition:
                    self.applied = version
                    self.condition.notify_all()
                    if self.version == version:
                        busy = gliding or tapping
                        self.condition.wait(_FRAME_SECONDS if busy else _IDLE_SECONDS)
        except Exception:
            logger.warning("The pointer overlay failed", exc_info=True)
            with self.condition:
                self.pointer_until = 0.0
                self.numbers, self.watched = None, ()
                self.marks = ()
                self.thread = None
                self.condition.notify_all()
        finally:
            for layer in (pointer, ring, numbers, *marks.values()):
                if layer is not None:
                    layer.close()


_overlay = _Overlay()


def point_at(x: int, y: int) -> float:
    """Glide the blue pointer to a point.

    Returns:
        The seconds until it arrives.
    """
    now = time.monotonic()
    with _overlay.condition:
        if now < _overlay.pointer_until:
            start = _overlay.position(now)
        else:
            try:
                start = win32gui.GetCursorPos()
            except Exception:
                start = (x, y)  # The secure desktop hides the cursor position.
        _overlay.start_point, _overlay.target = start, (x, y)
        _overlay.moved_at = now
        glide = _overlay.glide = SLOW_GLIDE_SECONDS if slow_pointer.get() else GLIDE_SECONDS
        _overlay.pointer_until = now + glide + _LINGER_SECONDS
        _overlay.tap_at = None
        _overlay.changed_locked()
    return glide


def tap() -> None:
    """Show a ring at the pointer's target, as for a click."""
    with _overlay.condition:
        now = time.monotonic()
        if now >= _overlay.pointer_until:
            return
        _overlay.tap_at = now
        _overlay.pointer_until = now + _LINGER_SECONDS
        _overlay.changed_locked()


def show_numbers(badges: Sequence[Badge], bounds: Box, seconds: float) -> list[int]:
    """Draw the numbers of up to MAX_NUMBERS elements for a time.

    Returns:
        The numbers that found a place, in ascending order.

    Raises:
        RuntimeError: If the numbers could not be drawn.
    """
    rendered = _numbers_bitmap(list(badges)[:MAX_NUMBERS], bounds)
    if rendered is None:
        clear_numbers()
        return []
    box, pixels, numbers = rendered
    drawn = set(numbers)
    with _overlay.condition:
        _overlay.numbers = (box, pixels)
        _overlay.numbers_until = time.monotonic() + seconds
        _overlay.watched = tuple(b for b in badges if b.number in drawn and b.window)
        version = _overlay.changed_locked()
        if not _overlay.wait_applied_locked(version) or _overlay.numbers is None:
            raise RuntimeError("The numbers could not be drawn on the screen")
    return numbers


def clear_numbers() -> bool:
    """Take the numbers off the screen. Returns whether there were any."""
    with _overlay.condition:
        if _overlay.numbers is None:
            return False
        _overlay.numbers, _overlay.watched = None, ()
        version = _overlay.changed_locked()
        _overlay.wait_applied_locked(version)
    return True


def show_mark(box: Box, pixels: bytes, seconds: float) -> None:
    """Add a picture that points something out.

    Raises:
        RuntimeError: If it could not be drawn.
    """
    mark = _Mark(box, pixels, time.monotonic() + seconds)
    with _overlay.condition:
        _overlay.marks = (*_overlay.marks, mark)
        version = _overlay.changed_locked()
        if not _overlay.wait_applied_locked(version) or mark not in _overlay.marks:
            raise RuntimeError("The mark could not be drawn on the screen")


def clear_marks() -> None:
    """Take every mark off the screen."""
    with _overlay.condition:
        if _overlay.marks:
            _overlay.marks = ()
            _overlay.wait_applied_locked(_overlay.changed_locked())


def stop() -> None:
    """Take everything off the screen and end the thread."""
    with _overlay.condition:
        _overlay.pointer_until = 0.0
        _overlay.numbers, _overlay.watched = None, ()
        _overlay.marks = ()
        thread = _overlay.thread
        _overlay.condition.notify_all()
    if thread is not None:
        thread.join(timeout=_ACK_SECONDS)
