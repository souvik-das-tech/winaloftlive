"""Pictures that point something out: a label, a box or a line, with a few words.

They are drawn with Qt, which shapes Bengali and Hindi correctly and finds a font for every
letter. ``pointer_overlay`` puts them on the screen.
"""

from __future__ import annotations

from dataclasses import dataclass

import win32api
import win32con

from winaloftlive.desktop.pointer_overlay import Box, scale_at

LABEL, BOX, LINE = "label", "box", "line"
MAX_TEXT = 200
_BLUE = (45, 145, 255)


@dataclass(frozen=True)
class Picture:
    """Premultiplied BGRA pixels and where they belong."""

    box: Box
    pixels: bytes


def display_at(x: int, y: int) -> Box:
    """Return the bounds of the display with this point."""
    monitor = win32api.MonitorFromPoint((x, y), win32con.MONITOR_DEFAULTTONEAREST)
    return tuple(win32api.GetMonitorInfo(monitor)["Monitor"])


def _within(value: int, size: int, low: int, high: int) -> int:
    return max(low + 8, min(value, high - 8 - size))


def place_caption(kind: str, target: Box, size: tuple[int, int], gap: int, bounds: Box) -> Box:
    """Choose a place for the words that does not cover what they are about."""
    width, height = size
    left, top, right, bottom = target
    above, below = top - gap - height, bottom + gap
    fits_above, fits_below = above >= bounds[1] + 8, below + height <= bounds[3] - 8
    if kind == LABEL:
        y = above if fits_above or not fits_below else below
    else:
        y = below if fits_below or not fits_above else above
    x = _within((left + right - width) // 2, width, bounds[0], bounds[2])
    y = _within(y, height, bounds[1], bounds[3])
    return x, y, x + width, y + height


def draw(kind: str, start: tuple[int, int], end: tuple[int, int], text: str) -> Picture:
    """Draw one mark.

    Args:
        kind: label, box or line.
        start: The place itself for a label, else a corner or an end, in screen pixels.
        end: The other corner or end. The same as start for a label.
        text: A few words, or nothing for a box or a line.
    """
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPolygonF

    scale = scale_at(*start)
    bounds = display_at(*start)
    target = (
        min(start[0], end[0]), min(start[1], end[1]), max(start[0], end[0]), max(start[1], end[1]),
    )  # fmt: skip
    if kind == BOX:  # A little outside of what it frames, but on the screen.
        pad, edge = round(8 * scale), round(4 * scale)
        target = (
            max(bounds[0] + edge, target[0] - pad), max(bounds[1] + edge, target[1] - pad),
            min(bounds[2] - edge, target[2] + pad), min(bounds[3] - edge, target[3] + pad),
        )  # fmt: skip

    font = QFont("Segoe UI")
    font.setFamilies(["Segoe UI", "Nirmala UI"])
    font.setPixelSize(round(16 * scale))
    font.setWeight(QFont.Weight.DemiBold)
    flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter
    caption = None
    if text:
        words = QFontMetricsF(font).boundingRect(
            QRectF(0, 0, min(380 * scale, bounds[2] - bounds[0] - 60), 2000), flags, text
        )
        size = round(words.width() + 26 * scale), round(words.height() + 14 * scale)
        caption = place_caption(kind, target, size, round(14 * scale), bounds)

    margin = round(6 * scale)
    parts = [target, caption] if caption else [target]
    left = min(part[0] for part in parts) - margin
    top = min(part[1] for part in parts) - margin
    right = max(part[2] for part in parts) + margin
    bottom = max(part[3] for part in parts) + margin
    image = QImage(right - left, bottom - top, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(-left, -top)
    blue, white = QColor(*_BLUE), QColor(255, 255, 255)

    # White below blue, so it can be seen on every background.
    for color, width in ((white, 7.0), (blue, 4.0)):
        painter.setPen(
            QPen(color, width * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        if kind == BOX:
            shape = QRectF(target[0], target[1], target[2] - target[0], target[3] - target[1])
            painter.drawRoundedRect(shape, 10 * scale, 10 * scale)
        elif kind == LINE:
            painter.drawLine(QPointF(*start), QPointF(*end))
    if caption:
        shape = QRectF(caption[0], caption[1], caption[2] - caption[0], caption[3] - caption[1])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(blue)
        painter.drawRoundedRect(shape, 10 * scale, 10 * scale)
        if kind == LABEL:
            x, y = start
            side = shape.bottom() - 1 if shape.center().y() < y else shape.top() + 1
            foot = max(shape.left() + 16 * scale, min(x, shape.right() - 16 * scale))
            painter.drawPolygon(
                QPolygonF([QPointF(foot - 8 * scale, side), QPointF(foot + 8 * scale, side),
                           QPointF(x, y)])
            )  # fmt: skip
        painter.setPen(white)
        painter.setFont(font)
        painter.drawText(shape.adjusted(8 * scale, 0, -8 * scale, 0), flags, text)
    painter.end()
    return Picture((left, top, right, bottom), bytes(image.constBits()))
