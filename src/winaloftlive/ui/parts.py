"""Hand-drawn parts of the bar: round buttons, the logo and the voice shape."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QRadioButton, QWidget

TEXT = "#ffffff"
MINT = "#5fe3b1"
TEAL = "#129c86"
PINE = "#0b5a5c"
DARK = "#0d2b2a"
FILL = QColor(255, 255, 255, 28)
FILL_HOVER = QColor(255, 255, 255, 52)
SOFT = QColor(214, 238, 232, 215)

STYLE = """
* { font-family: "Segoe UI Variable Text", "Segoe UI", "Nirmala UI"; font-size: 14px; color: #fff; }
#panel {
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #23413f, stop:1 #10211f);
  border: 1px solid rgba(255, 255, 255, 34); border-radius: 22px;
}
QLineEdit { background: transparent; border: 0; padding: 0; selection-background-color: #0f7d6b; }
QScrollArea, #content { background: transparent; border: 0; }
#heard, #step { color: rgba(214, 238, 232, 215); font-size: 13px; }
#title { font-size: 16px; font-weight: 600; }
#note { color: rgba(214, 238, 232, 215); font-size: 13px; }
#keys { background: rgba(5, 20, 18, 160); border-radius: 10px; }
#key { background: #e8f5f1; color: #0d2b2a; border-radius: 6px; border-bottom: 3px solid #7fb5a8;
  padding: 7px 12px; font-size: 15px; font-weight: 600; }
#wishes { background: rgba(5, 20, 18, 160); border: 1px solid rgba(255, 255, 255, 34);
  border-radius: 10px; padding: 8px; }
#segments { background: rgba(5, 20, 18, 160); border-radius: 10px; }
#segments QPushButton { background: transparent; border-radius: 8px; padding: 5px 12px; font-size: 13px; }
#segments QPushButton:checked { background: rgba(255, 255, 255, 52); }
#segments QPushButton:focus { border: 2px solid #fff; padding: 3px 10px; }
#warning { color: #ffc56b; font-size: 13px; }
#error { color: #ffc56b; background: transparent; }
#live { color: #5fe3b1; font-size: 11px; font-weight: 700; }
#tape { background: rgba(217, 45, 32, 70); border-radius: 14px; }
#tape QLabel { font-size: 13px; }
#countdown { color: rgba(214, 238, 232, 170); font-size: 12px; }
#detail {
  background: rgba(5, 20, 18, 160); border: 0; border-radius: 10px; padding: 8px;
  font-family: Consolas, "Nirmala UI"; font-size: 13px;
}
QPushButton { background: rgba(255, 255, 255, 28); border: 0; border-radius: 16px; padding: 7px 16px;
  font-weight: 600; }
QPushButton:hover { background: rgba(255, 255, 255, 52); }
QPushButton:focus { border: 2px solid #fff; padding: 5px 14px; }
QPushButton#allow { background: #fff; color: #0d2b2a; }
QPushButton#allow:hover { background: #d5ebe4; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(255, 255, 255, 60); border-radius: 4px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
  background: transparent; height: 0; }
"""


#: The setup window: a normal, light window with a lot to read.
SETUP_STYLE = """
#setup { background: #f5f8f7; }
#setup * { font-family: "Segoe UI Variable Text", "Segoe UI", "Nirmala UI"; font-size: 14px; color: #17302d; }
#setup #heading { font-size: 23px; font-weight: 600; }
#setup #step { font-size: 15px; font-weight: 600; }
#setup #small { font-size: 12px; color: #4b625e; }
#setup #message { color: #a32a1c; }
QLineEdit { background: #fff; border: 1px solid #8ca39e; border-radius: 7px; padding: 9px 11px; }
QLineEdit:focus { border: 2px solid #0f7d6b; padding: 8px 10px; }
QPushButton { background: #fff; border: 1px solid #8ca39e; border-radius: 7px; padding: 9px 16px; }
QPushButton:hover { background: #e6efec; }
QPushButton:focus { border: 2px solid #0f7d6b; padding: 8px 15px; }
QPushButton:disabled { color: #7f918d; background: #e9eeec; }
QPushButton#primary { background: #0f6f61; border-color: #0f6f61; color: #fff; font-weight: 600; padding: 11px; }
QPushButton#primary:hover { background: #0b5a4f; }
QPushButton#primary:focus { border: 2px solid #17302d; padding: 10px; }
QPushButton#primary:disabled { background: #b9c9c5; border-color: #b9c9c5; color: #40534f; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #7d9a94; border-radius: 4px;
    background: #ffffff; }
QCheckBox::indicator:checked { background: #0f6f61; border: 1px solid #0f6f61; }
"""


def accent_gradient(size: float) -> QLinearGradient:
    """The colours of the logo and the microphone button."""
    gradient = QLinearGradient(0, 0, size * 0.8, size)
    gradient.setColorAt(0, QColor(MINT))
    gradient.setColorAt(0.55, QColor(TEAL))
    gradient.setColorAt(1, QColor(PINE))
    return gradient


def logo(size: int) -> QPixmap:
    """Draw the logo: a voice inside of a window."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(accent_gradient(size))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)
    painter.setBrush(QColor(TEXT))
    width = size * 0.085
    for place, height in zip((0.22, 0.36, 0.5, 0.64, 0.78), (0.2, 0.42, 0.62, 0.34, 0.16)):
        bar = QRectF(size * place - width / 2, size * (0.5 - height / 2), width, size * height)
        painter.drawRoundedRect(bar, width / 2, width / 2)
    painter.end()
    return pixmap


class RoundButton(QAbstractButton):
    """A round button with a drawn icon: mic, stop, sound, mute, options, back or close."""

    def __init__(self, kind: str, tip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_as(kind, tip)

    def show_as(self, kind: str, tip: str) -> None:
        """Change the icon and its name."""
        self.kind = kind
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def sizeHint(self) -> QSize:
        """Always the same size."""
        return QSize(32, 32)

    def paintEvent(self, _: object) -> None:
        """Draw the circle and the icon."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1 if self.isEnabled() else 0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        ink = QColor(TEXT)
        if self.kind == "mic":
            painter.setBrush(accent_gradient(32))
        elif self.kind == "stop":
            painter.setBrush(QColor("#d5ebe4" if self.underMouse() else TEXT))
            ink = QColor(DARK)
        else:
            painter.setBrush(FILL_HOVER if self.underMouse() else FILL)
        painter.drawEllipse(QRectF(1, 1, 30, 30))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(TEXT), 1.5))
            painter.drawEllipse(QRectF(1, 1, 30, 30))
        pen = QPen(ink, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == "mic":
            painter.drawRoundedRect(QRectF(13, 8, 6, 10), 3, 3)
            painter.drawArc(QRectF(10, 9.5, 12, 12), 180 * 16, 180 * 16)
            painter.drawLine(QPointF(16, 21.5), QPointF(16, 24))
        elif self.kind == "stop":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(11.5, 11.5, 9, 9), 2, 2)
        elif self.kind == "close":
            painter.drawLine(QPointF(12, 12), QPointF(20, 20))
            painter.drawLine(QPointF(20, 12), QPointF(12, 20))
        elif self.kind == "back":
            painter.drawPolyline([QPointF(18, 11.5), QPointF(13.5, 16), QPointF(18, 20.5)])
        elif self.kind == "options":
            for y, knob in ((13, 18.5), (19, 13.5)):
                painter.drawLine(QPointF(10, y), QPointF(knob - 2, y))
                painter.drawLine(QPointF(knob + 2, y), QPointF(22, y))
                painter.drawEllipse(QPointF(knob, y), 2, 2)
        else:
            horn = QPainterPath(QPointF(9.5, 14))
            for x, y in ((12, 14), (15.5, 11), (15.5, 21), (12, 18), (9.5, 18)):
                horn.lineTo(x, y)
            horn.closeSubpath()
            painter.drawPath(horn)
            if self.kind == "sound":
                painter.drawArc(QRectF(13.5, 12.5, 7, 7), -55 * 16, 110 * 16)
                painter.drawArc(QRectF(11.5, 9.5, 13, 13), -50 * 16, 100 * 16)
            else:
                painter.drawLine(QPointF(18.5, 14), QPointF(22.5, 18))
                painter.drawLine(QPointF(22.5, 14), QPointF(18.5, 18))


def _paint_words(painter: QPainter, font: QFont, left: int, title: str, detail: str) -> None:
    """Draw a bold line with a softer one below it."""
    bold = QFont(font)
    bold.setWeight(QFont.Weight.DemiBold)
    painter.setFont(bold)
    painter.setPen(QColor(TEXT))
    painter.drawText(QPointF(left, 21 if detail else 30), title)
    small = QFont(font)
    small.setPixelSize(13)
    painter.setFont(small)
    painter.setPen(SOFT)
    painter.drawText(QPointF(left, 40), detail)


class OptionRow(QAbstractButton):
    """A setting with its value. Pressing it opens its page."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self._title = title
        self._value = ""
        self.setFixedHeight(50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def value(self) -> str:
        """What is shown below the title."""
        return self._value

    def show_value(self, value: str) -> None:
        """Show what is chosen now."""
        self._value = value
        self.setAccessibleName(f"{self._title}: {value}" if value else self._title)
        self.update()

    def sizeHint(self) -> QSize:
        """As wide as there is room."""
        return QSize(200, 50)

    def paintEvent(self, _: object) -> None:
        """Draw the words and an arrow."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(TEXT), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(FILL if self.underMouse() else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        _paint_words(painter, self.font(), 10, self._title, self._value)
        painter.setPen(QPen(SOFT, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 18, self.height() / 2
        painter.drawPolyline([QPointF(x, y - 4.5), QPointF(x + 4.5, y), QPointF(x, y + 4.5)])


class Switch(QAbstractButton):
    """A setting that is on or off."""

    def __init__(self, title: str, detail: str = "") -> None:
        super().__init__()
        self._detail = detail
        self.setText(title)
        self.setAccessibleName(title)
        self.setAccessibleDescription(detail)
        self.setCheckable(True)
        self.setFixedHeight(50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        """As wide as there is room."""
        return QSize(200, 50)

    def paintEvent(self, _: object) -> None:
        """Draw the words and the switch."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(TEXT), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(FILL if self.underMouse() else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        _paint_words(painter, self.font(), 10, self.text(), self._detail)
        track = QRectF(self.width() - 46, self.height() / 2 - 10, 36, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TEAL) if self.isChecked() else FILL_HOVER)
        painter.drawRoundedRect(track, 10, 10)
        painter.setBrush(QColor(TEXT))
        knob = track.right() - 10 if self.isChecked() else track.left() + 10
        painter.drawEllipse(QPointF(knob, track.center().y()), 7.5, 7.5)


class Choice(QRadioButton):
    """One of several answers, with a line that explains it."""

    def __init__(self, title: str, detail: str, badge: str = "") -> None:
        super().__init__(title)
        self._detail = detail
        self._badge = badge
        self.setAccessibleDescription(detail)
        self.setFixedHeight(50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        """As wide as there is room."""
        return QSize(200, 50)

    def hitButton(self, pos: QPoint) -> bool:
        """The whole row can be pressed."""
        return self.rect().contains(pos)

    def paintEvent(self, _: object) -> None:
        """Draw the circle, the words and the badge."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(TEXT), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(FILL if self.underMouse() else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        middle = QPointF(20, self.height() / 2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.isChecked():
            painter.setPen(QPen(QColor(TEXT), 5))
            painter.drawEllipse(middle, 7, 7)
        else:
            painter.setPen(QPen(SOFT, 1.5))
            painter.drawEllipse(middle, 9, 9)
        _paint_words(painter, self.font(), 42, self.text(), self._detail)
        if self._badge:
            small = QFont(self.font())
            small.setPixelSize(12)
            painter.setFont(small)
            width = painter.fontMetrics().horizontalAdvance(self._badge) + 18
            place = QRectF(self.width() - width - 10, 6, width, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(FILL_HOVER)
            painter.drawRoundedRect(place, 6, 6)
            painter.setPen(QColor(TEXT))
            painter.drawText(place, Qt.AlignmentFlag.AlignCenter, self._badge)


class Wave(QWidget):
    """Moves with the voice, so people see that they are heard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(56, 26)
        self._level = self._target = 0.0
        self._time = 0.0
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._step)

    def set_level(self, level: float) -> None:
        """Take the latest loudness, 0 to 1."""
        self._target = level

    def showEvent(self, _: object) -> None:
        """Only draw while visible."""
        self._timer.start()

    def hideEvent(self, _: object) -> None:
        """Only draw while visible."""
        self._timer.stop()
        self._level = self._target = 0.0

    def _step(self) -> None:
        self._level += (self._target - self._level) * 0.3
        self._time += 0.033
        self.update()

    def paintEvent(self, _: object) -> None:
        """Draw nine bars, tallest in the middle."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(MINT))
        for index in range(9):
            shape = math.sin(math.pi * (index + 1) / 10)
            sway = 0.6 + 0.4 * math.sin(self._time * 7 + index * 1.3)
            height = 3 + shape * sway * self._level * 23
            painter.drawRoundedRect(QRectF(index * 6 + 1, 13 - height / 2, 3.4, height), 1.7, 1.7)
