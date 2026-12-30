"""The floating bar: type or speak, watch the steps, allow or stop."""

from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from winaloftlive.desktop.approval import ANSWER_SECONDS
from winaloftlive.ui.options import Options
from winaloftlive.ui.parts import STYLE, RoundButton, Wave, logo

WIDTH = 500
MARGIN = 16  # Room for the shadow.
REPLY_HEIGHT = 240
TAPE_HEIGHT = 44
IGNORE_FIRST_MS = 500  # A click already on its way must not answer a question.
BUSY = ("connecting", "thinking", "working")


class _Handle(QLabel):
    """The logo. Dragging it moves the bar."""

    def __init__(self, bar: Bar) -> None:
        super().__init__()
        self._bar = bar
        self._grip: QPoint | None = None
        self.setPixmap(logo(56))
        self.setScaledContents(True)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("Drag to move")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Start to drag."""
        self._grip = event.globalPosition().toPoint() - self._bar.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Drag."""
        if self._grip is not None:
            self._bar.move(event.globalPosition().toPoint() - self._grip)

    def mouseReleaseEvent(self, _: QMouseEvent) -> None:
        """Drop."""
        self._grip = None
        self._bar.dropped()


class Bar(QWidget):
    """Shows what the session says, and passes on what the user does."""

    asked = Signal(str)
    mic_pressed = Signal()
    stop_pressed = Signal()
    voice_toggled = Signal()
    answered = Signal(bool)
    moved = Signal(int, int)
    hidden = Signal()
    recording_done = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("WinAloftLive")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(WIDTH + 2 * MARGIN)
        self._state = "idle"
        self._listening = False
        self._asking = False
        self._voice_allows = False
        self._asked_for = QElapsedTimer()
        #: Middle of the input row on the screen. The sheet grows away from it.
        self._anchor = QPoint()

        self._panel = QFrame(objectName="panel")
        shadow = QGraphicsDropShadowEffect(self, blurRadius=MARGIN * 1.6, offset=QPoint(0, 4))
        shadow.setColor(QColor(2, 7, 21, 170))
        self._panel.setGraphicsEffect(shadow)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        outer.addWidget(self._panel)
        self._stack = QBoxLayout(QBoxLayout.Direction.BottomToTop, self._panel)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.setSpacing(0)
        self._row = self._build_row()
        self._sheet = self._build_sheet()
        self._stack.addWidget(self._row)
        self._tape = self._build_tape()
        self._stack.addWidget(self._tape)
        self._stack.addWidget(self._sheet)
        self.options = Options()
        self.options.closed.connect(self._close_options)
        self.options.resized.connect(self._settle)
        self._stack.addWidget(self.options)
        self._tape.hide()
        self._sheet.hide()
        self.options.hide()
        #: The sheet has something to show once the settings are closed.
        self._sheet_waits = False

    def _build_row(self) -> QWidget:
        row = QWidget()
        row.setFixedHeight(46)
        line = QHBoxLayout(row)
        line.setContentsMargins(9, 0, 7, 0)
        line.setSpacing(9)
        self._wave = Wave()
        self._wave.hide()
        self._input = QLineEdit()
        self._input.setAccessibleName("Ask WinAloftLive")
        self._input.setMaxLength(8000)
        self._input.returnPressed.connect(self._submit)
        self._live = QLabel("● LIVE", objectName="live")
        self._live.setToolTip("Your screen and voice are going to Google Gemini")
        self._live.hide()
        self._voice = RoundButton("mute", "")
        self._voice.clicked.connect(self.voice_toggled)
        self._gear = RoundButton("options", "Settings")
        self._gear.clicked.connect(self._toggle_options)
        self._go = RoundButton("mic", "Start listening")
        self._go.clicked.connect(self._press_go)
        self._close = RoundButton("close", "Close")
        self._close.clicked.connect(self.close_all)
        parts = (_Handle(self), self._wave, self._input, self._live, self._voice, self._gear)
        for part in (*parts, self._go, self._close):
            line.addWidget(part)
        self._show_placeholder()
        return row

    def _build_tape(self) -> QWidget:
        """The line that says that the user's clicks are being noted."""
        holder = QWidget()
        holder.setFixedHeight(TAPE_HEIGHT)
        around = QHBoxLayout(holder)
        around.setContentsMargins(8, 4, 8, 4)
        tape = QFrame(objectName="tape")
        line = QHBoxLayout(tape)
        line.setContentsMargins(12, 0, 4, 0)
        self._tape_text = QLabel()
        line.addWidget(self._tape_text, 1)
        done = QPushButton("Done")
        done.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        done.clicked.connect(self._finish_recording)
        line.addWidget(done)
        around.addWidget(tape)
        return holder

    def _build_sheet(self) -> QWidget:
        sheet = QWidget()
        column = QVBoxLayout(sheet)
        column.setContentsMargins(16, 12, 16, 12)
        column.setSpacing(8)
        top = QHBoxLayout()
        self._heard = QLabel(objectName="heard", wordWrap=True)
        self._heard.setTextFormat(Qt.TextFormat.PlainText)
        close = RoundButton("close", "Close")
        close.setFixedSize(32, 32)
        close.clicked.connect(self.close_all)
        top.addWidget(self._heard, 1)
        top.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(top)

        self._step = QLabel(objectName="step")
        self._step.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self._step)

        self._reply = QLabel(objectName="content", wordWrap=True)
        self._reply.setTextFormat(Qt.TextFormat.PlainText)
        self._reply.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._reply.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._scroll = QScrollArea(widgetResizable=True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(self._reply)
        self._scroll.viewport().setAutoFillBackground(False)
        column.addWidget(self._scroll)

        self._question = QWidget()
        box = QVBoxLayout(self._question)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        self._title = QLabel(objectName="title")
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._detail = QPlainTextEdit(objectName="detail", readOnly=True)
        self._detail.setFixedHeight(110)
        self._countdown = QLabel(objectName="countdown")
        self._clock = QTimer(self, interval=500)
        self._clock.timeout.connect(self._count_down)
        buttons = QHBoxLayout()
        self._deny = QPushButton("Don't allow")
        self._allow = QPushButton("Allow", objectName="allow")
        self._deny.clicked.connect(lambda: self._answer(False))
        self._allow.clicked.connect(lambda: self._answer(True))
        buttons.addWidget(self._countdown)
        buttons.addStretch()
        buttons.addWidget(self._deny)
        buttons.addWidget(self._allow)
        box.addWidget(self._title)
        box.addWidget(self._detail)
        box.addLayout(buttons)
        column.addWidget(self._question)
        return sheet

    # Placing ----------------------------------------------------------------------------

    def _area(self, point: QPoint) -> QRect:
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def place(self, x: int | None, y: int | None) -> None:
        """Put the input row at a saved position, or at the bottom of the main display."""
        if x is None or y is None:
            area = QGuiApplication.primaryScreen().availableGeometry()
            self._anchor = QPoint(area.center().x(), area.bottom() - 44)
        else:
            self._anchor = QPoint(x, y)
        self._settle()

    def dropped(self) -> None:
        """Remember where the user left the bar."""
        self._anchor = self._row.mapToGlobal(self._row.rect().center())
        self._settle()
        self.moved.emit(self._anchor.x(), self._anchor.y())

    def _settle(self) -> None:
        """Size the window to its content, and keep the input row where it is."""
        area = self._area(self._anchor)
        half = WIDTH // 2 + 4
        self._anchor.setX(max(area.left() + half, min(area.right() - half, self._anchor.x())))
        self._anchor.setY(max(area.top() + 30, min(area.bottom() - 30, self._anchor.y())))
        up = self._anchor.y() > area.center().y()
        direction = QBoxLayout.Direction.BottomToTop if up else QBoxLayout.Direction.TopToBottom
        self._stack.setDirection(direction)
        if self._sheet.isVisibleTo(self._panel):
            self._fit_text()
        fixed = self._row.height() + 2 * MARGIN
        if self._tape.isVisibleTo(self._panel):
            fixed += TAPE_HEIGHT
        height = fixed
        page = self.options if self.options.isVisibleTo(self._panel) else self._sheet
        if page.isVisibleTo(self._panel):
            # Measured directly: the outer layouts still hold the size from before the change.
            column = page.layout()
            column.invalidate()
            column.activate()
            # Without any wrapped text there is no height for a width, and Qt returns -1.
            needed = column.totalHeightForWidth(WIDTH)
            height += needed if needed >= 0 else column.totalSizeHint().height()
        page.setFixedHeight(max(0, height - fixed))
        row = MARGIN + self._row.height() // 2
        top = self._anchor.y() + row - height if up else self._anchor.y() - row
        self.setFixedHeight(height)
        self.move(self._anchor.x() - self.width() // 2, top)

    def _fit_text(self) -> None:
        width = WIDTH - 34
        needed = self._reply.heightForWidth(width - 10) if self._reply.text() else 0
        self._scroll.setVisible(bool(needed))
        self._scroll.setFixedHeight(min(REPLY_HEIGHT, needed + 4))
        self._heard.setFixedHeight(max(32, min(64, self._heard.heightForWidth(width - 40))))

    def _open_sheet(self) -> None:
        if not self.isVisible():
            return  # Late news from work that ended when the bar was closed.
        self._gear.setEnabled(not self._asking)
        if self.options.isVisibleTo(self._panel):
            if not self._asking:
                self._sheet_waits = True
                return
            self.options.hide()
        self._sheet.show()
        self._close.hide()  # The sheet has its own.
        self._step.setVisible(bool(self._step.text()))
        self._question.setVisible(self._asking)
        self._settle()

    def dismiss(self) -> None:
        """Close the sheet and the settings. An open question counts as no."""
        if self._asking:
            self._answer(False)
        self.options.hide()
        self._sheet.hide()
        self._close.show()
        self._reply.clear()
        self._heard.clear()
        self._step.clear()
        self._settle()

    def close_all(self) -> None:
        """Stop everything and take the whole bar off the screen."""
        self.stop_pressed.emit()
        self.dismiss()
        self._input.clear()
        self.hide()
        self.hidden.emit()

    # Settings ---------------------------------------------------------------------------

    def _toggle_options(self) -> None:
        if self.options.isVisibleTo(self._panel):
            self._close_options()
            return
        self._sheet_waits = self._sheet.isVisibleTo(self._panel)
        self._sheet.hide()
        self._close.hide()  # The settings have their own.
        self.options.show()
        self.options.open("main")

    def _close_options(self) -> None:
        self.options.hide()
        if self._sheet_waits:
            self._open_sheet()
        else:
            self._close.show()
            self._settle()

    # What the session says --------------------------------------------------------------

    def show_state(self, state: str) -> None:
        """Show what is going on: idle, connecting, listening, thinking or working."""
        self._state = state
        words = {"connecting": "Connecting…", "thinking": "Thinking…"}
        if state in words:
            self._step.setText(words[state])
            self._open_sheet()
        elif state != "working":
            self._step.clear()
            if self._sheet.isVisible():
                self._open_sheet()
        self._show_buttons()

    def show_listening(self, listening: bool) -> None:
        """Show whether the microphone is open."""
        self._listening = listening
        self._wave.setVisible(listening)
        self._live.setVisible(listening)
        self._show_buttons()
        self._show_placeholder()

    def show_level(self, level: float) -> None:
        """Move the voice shape."""
        self._wave.set_level(level)

    def show_heard(self, text: str) -> None:
        """Show the words that were understood."""
        self._heard.setText(text)
        self._show_text("", error=False)

    def show_step(self, text: str) -> None:
        """Show the current step."""
        self._step.setText(text)
        self._open_sheet()

    def show_reply(self, text: str) -> None:
        """Show the answer so far."""
        self._show_text(text, error=False)

    def show_error(self, text: str) -> None:
        """Show what went wrong."""
        self._show_text(text, error=True)

    def _show_text(self, text: str, *, error: bool) -> None:
        self._reply.setObjectName("error" if error else "content")
        self._reply.style().polish(self._reply)
        self._reply.setText(text)
        self._open_sheet()
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def show_recording(self, recording: bool) -> None:
        """Show that clicks are being noted, for as long as they are."""
        self._tape.setVisible(recording)
        if recording:
            self.show()
        self._settle()

    def _finish_recording(self) -> None:
        self.show_recording(False)
        self.recording_done.emit()

    def _count_down(self) -> None:
        left = max(0, ANSWER_SECONDS - self._asked_for.elapsed() // 1000)
        if not self._listening:
            text = f"No answer in {left} s means no"
        elif self._voice_allows:
            text = f"Say “Allow” or “No” · {left} s"
        else:
            text = f"Click to allow, or say “No” · {left} s"
        self._countdown.setText(text)
        if not self._asking:
            self._clock.stop()

    def show_question(self, title: str, detail: str, voice: bool = False) -> None:
        """Ask before a risky step. The way out has the focus."""
        self._asking = True
        self._voice_allows = voice
        self._asked_for.start()
        self._count_down()
        self._clock.start()
        self._title.setText(title)
        self._detail.setPlainText(detail)
        self._detail.setVisible(bool(detail))
        self._reply.clear()
        self.show()
        self._open_sheet()
        self.raise_()
        self.activateWindow()
        self._deny.setFocus()

    def close_question(self) -> None:
        """The question no longer matters."""
        if self._asking:
            self._asking = False
            self._open_sheet()

    def show_voice(self, on: bool) -> None:
        """Show whether answers are spoken."""
        self._voice.show_as(
            "sound" if on else "mute", "Spoken replies are on" if on else "Spoken replies are off"
        )

    def _show_buttons(self) -> None:
        if self.busy or self._listening:
            self._go.show_as("stop", "Stop")
        else:
            self._go.show_as("mic", "Start listening")

    def _show_placeholder(self) -> None:
        self._input.setPlaceholderText(
            "Listening… or type here" if self._listening else "Ask WinAloftLive…"
        )

    @property
    def busy(self) -> bool:
        """Whether a request is being worked on."""
        return self._state in BUSY

    @property
    def listening(self) -> bool:
        """Whether the microphone is open."""
        return self._listening

    # What the user does -----------------------------------------------------------------

    def _submit(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self._heard.setText(text)
        self._show_text("", error=False)
        self.asked.emit(text)

    def _press_go(self) -> None:
        if self.busy or self._listening:
            self.stop_pressed.emit()
        else:
            self.mic_pressed.emit()

    def _answer(self, allowed: bool) -> None:
        if not self._asking or (allowed and self._asked_for.elapsed() < IGNORE_FIRST_MS):
            return
        self._asking = False
        self._open_sheet()
        self.answered.emit(allowed)

    def bring_up(self) -> None:
        """Show the bar, ready to type."""
        self.show()
        self._settle()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escape goes one step back: question, settings, work, bar."""
        if event.key() != Qt.Key.Key_Escape:
            super().keyPressEvent(event)
        elif self._asking:
            self._answer(False)
        elif self.options.isVisibleTo(self._panel):
            self.options.back()
        elif self.busy or self._listening:
            self.stop_pressed.emit()
        else:
            self.close_all()
