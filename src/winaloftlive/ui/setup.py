"""The window that asks for the Gemini key, on the first start or from the tray menu."""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from winaloftlive.live.key import clean_key
from winaloftlive.ui.parts import SETUP_STYLE, logo

KEY_PAGE = "https://aistudio.google.com/apikey"
TERMS_PAGE = "https://ai.google.dev/gemini-api/terms"


class SetupWindow(QDialog):
    """Takes a key, has it checked, and hands it over with ``ready``."""

    ready = Signal(str)
    _checked = Signal(str, str)

    def __init__(self, check: Callable[[str], str], parent: QWidget | None = None) -> None:
        """Make the window. ``check`` returns what is wrong with a key; it runs on a thread."""
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        self._check = check
        self.setObjectName("setup")
        self.setWindowTitle("WinAloftLive setup")
        self.setStyleSheet(SETUP_STYLE)
        self.setFixedWidth(540)
        column = QVBoxLayout(self)
        column.setContentsMargins(32, 28, 32, 26)
        column.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(14)
        picture = QLabel()
        picture.setPixmap(logo(96))
        picture.setScaledContents(True)
        picture.setFixedSize(48, 48)
        top.addWidget(picture)
        top.addWidget(QLabel("Connect your Gemini key", objectName="heading"), 1)
        column.addLayout(top)
        column.addWidget(self._text(
            "WinAloftLive uses Google Gemini to see your screen and hear you. "
            "It needs a key of your own. You do this only once."
        ))

        column.addSpacing(8)
        column.addWidget(QLabel("1.  Get a key", objectName="step"))
        self._get = QPushButton("Open Google AI Studio")
        self._get.setAutoDefault(False)
        self._get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(KEY_PAGE)))
        column.addWidget(self._get, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self._text("Sign in with Google, press Create API key, and copy the key."))

        column.addSpacing(8)
        column.addWidget(QLabel("2.  Paste it here", objectName="step"))
        line = QHBoxLayout()
        self._field = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self._field.setAccessibleName("Gemini API key")
        self._field.setPlaceholderText("Your Gemini API key")
        self._field.setMaxLength(500)
        self._field.textChanged.connect(self._typed)
        self._paste = QPushButton("Paste")
        self._paste.setAutoDefault(False)
        self._paste.clicked.connect(self._take_clipboard)
        line.addWidget(self._field, 1)
        line.addWidget(self._paste)
        column.addLayout(line)
        show = QCheckBox("Show the key")
        show.toggled.connect(lambda on: self._field.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
        ))
        column.addWidget(show)

        self._message = self._text("")
        self._message.setObjectName("message")
        self._message.setMinimumHeight(2 * self._message.fontMetrics().lineSpacing() + 6)
        column.addWidget(self._message)
        self._start = QPushButton("Check and start", objectName="primary")
        self._start.setDefault(True)
        self._start.setEnabled(False)
        self._start.clicked.connect(self._submit)
        column.addWidget(self._start)

        column.addSpacing(6)
        privacy = self._text(
            "The key is saved encrypted on this PC and is sent only to Google. While the bar "
            "shows LIVE, or when you ask something, your screen, voice and text go to Google "
            "Gemini. With a free key, Google may use them to improve its products, and people "
            f'may read them. <a style="color:#0f6f61" href="{TERMS_PAGE}">Gemini API terms</a>'
        )
        privacy.setObjectName("small")
        privacy.setTextFormat(Qt.TextFormat.RichText)
        privacy.setOpenExternalLinks(True)
        column.addWidget(privacy)
        self._checked.connect(self._result)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        """Make room for all lines. Qt does not do that for wrapped text in a window."""
        for part in self.findChildren(QWidget):
            part.ensurePolished()
        self.layout().invalidate()
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width()))
        super().showEvent(event)

    @staticmethod
    def _text(words: str) -> QLabel:
        label = QLabel(words)
        label.setWordWrap(True)
        return label

    def _typed(self) -> None:
        self._message.clear()
        self._start.setEnabled(bool(clean_key(self._field.text())))

    def _take_clipboard(self) -> None:
        key = clean_key(QGuiApplication.clipboard().text())
        if key:
            self._field.setText(key)
            self._start.setFocus()
        else:
            self._message.setText("There is no text to paste. Copy the key first.")

    def _submit(self) -> None:
        key = clean_key(self._field.text())
        if not key or not self._field.isEnabled():
            return
        self._busy(True)
        self._message.setText("Checking the key with Google…")

        def work() -> None:
            try:
                problem = self._check(key)
            except Exception:
                problem = "The key could not be checked. Try again."
            try:
                self._checked.emit(key, problem)
            except RuntimeError:
                pass  # The app has quit meanwhile.

        threading.Thread(target=work, name="key-check", daemon=True).start()

    def _busy(self, busy: bool) -> None:
        for part in (self._field, self._paste, self._start):
            part.setEnabled(not busy)

    def _result(self, key: str, problem: str) -> None:
        self._busy(False)
        if not self.isVisible():
            return  # Closed while it was checked: the user did not go on.
        if problem:
            self._message.setText(problem)
            self._field.setFocus()
            return
        self.ready.emit(key)

    def bring_up(self) -> None:
        """Show an empty form in front."""
        if not self.isVisible():
            self._field.clear()
            self._message.clear()
        self.show()
        self.raise_()
        self.activateWindow()
        self._field.setFocus()
