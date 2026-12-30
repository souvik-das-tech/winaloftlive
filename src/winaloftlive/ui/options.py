"""The settings inside of the bar: one page at a time."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QHideEvent, QKeyEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from winaloftlive.desktop.approval import ALWAYS, NEVER, RISKY
from winaloftlive.live.settings import BOTH, MAX_INSTRUCTIONS, TASKBAR, TRAY
from winaloftlive.ui.parts import Choice, OptionRow, RoundButton, Switch
from winaloftlive.ui.window import hotkey_from
from winaloftlive.updates import Update

#: When to ask first: the value, its name, what it means and how the settings sum it up.
ASK_CHOICES = (
    (RISKY, "Only when it matters", "Paying, sending, deleting, files, commands.", "Asks when it matters"),
    (ALWAYS, "Every step", "Slower. You approve each click and keystroke.", "Asks at every step"),
    (NEVER, "Never", "WinAloftLive acts without checking with you.", "Never asks"),
)
_PLACES = ((TRAY, "Tray"), (TASKBAR, "Taskbar"), (BOTH, "Both"))
#: Must match what ``live.local`` understands.
QUICK_COMMANDS = (
    ("Scroll down", "or “scroll up a little”"),
    ("New tab", "in a browser or File Explorer"),
    ("Open Chrome", "or Edge, Firefox, Notepad, Calculator, Settings, Word, Excel, WhatsApp…"),
)
#: Page -> its title and the page behind it.
_PAGES = {
    "main": ("Settings", ""),
    "ask": ("Ask before", "main"),
    "hotkey": ("Shortcut", "main"),
    "more": ("More", "main"),
    "say": ("What you can say", "more"),
    "wishes": ("Instructions", "more"),
    "updates": ("Updates", "more"),
}


class _Keys(QFrame):
    """Shows a shortcut as keys, and takes a new one while ``catching``."""

    pressed = Signal(str)
    given_up = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="keys")
        self.catching = False
        self.setFixedHeight(88)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._line = QHBoxLayout(self)
        self._line.setSpacing(8)

    def show_words(self, words: list[str], name: str) -> None:
        """Show these words next to each other. ``name`` is key or note."""
        while item := self._line.takeAt(0):
            if part := item.widget():
                part.hide()
                part.deleteLater()
        self._line.addStretch()
        for word in words:
            label = QLabel(word, objectName=name)
            label.setSizePolicy(label.sizePolicy().Policy.Fixed, label.sizePolicy().Policy.Fixed)
            self._line.addWidget(label)
        self._line.addStretch()

    def event(self, event: QEvent) -> bool:
        """Take keys before Tab, Escape or a menu gets them."""
        if self.catching and event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if self.catching and event.type() == QEvent.Type.KeyPress:
            self._take(event)
            event.accept()
            return True
        return super().event(event)

    def _take(self, event: QKeyEvent) -> None:
        if event.key() in (
            Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta,
        ):  # fmt: skip
            return
        if event.key() == Qt.Key.Key_Escape:
            self.given_up.emit()
            return
        # An unknown key is handed on too, so that the user hears that it does not work.
        self.pressed.emit(hotkey_from(event.nativeVirtualKey(), event.modifiers()) or "?")

    def focusOutEvent(self, event: object) -> None:
        """The user went elsewhere."""
        super().focusOutEvent(event)
        if self.catching:
            self.given_up.emit()


class Options(QWidget):
    """Shows the settings and says what the user changes. It decides nothing itself."""

    closed = Signal()
    resized = Signal()
    ask_chosen = Signal(str)
    place_chosen = Signal(str)
    login_switched = Signal(bool)
    one_window_switched = Signal(bool)
    slower_mouse_switched = Signal(bool)
    instructions_saved = Signal(str)
    #: The present shortcut must be let go, or pressing it would do its work.
    capture_began = Signal()
    capture_ended = Signal()
    hotkey_pressed = Signal(str)
    update_wanted = Signal()
    setup_wanted = Signal()
    new_chat_wanted = Signal()
    quit_wanted = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._now = "main"
        self._hotkey = ""
        self._instructions = ""
        self._update: Update | None = None
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 12, 12, 8)
        column.setSpacing(4)
        top = QHBoxLayout()
        self._back = RoundButton("back", "Back")
        self._back.clicked.connect(self.back)
        self._title = QLabel(objectName="title")
        close = RoundButton("close", "Close settings")
        close.clicked.connect(self.closed)
        top.addWidget(self._back)
        top.addWidget(self._title, 1)
        top.addWidget(close)
        column.addLayout(top)
        self._pages = {
            "main": self._main_page(),
            "ask": self._ask_page(),
            "hotkey": self._hotkey_page(),
            "more": self._more_page(),
            "say": self._say_page(),
            "wishes": self._wishes_page(),
            "updates": self._updates_page(),
        }
        for page in self._pages.values():
            column.addWidget(page)
        self._problem = self._words("", "warning")
        column.addWidget(self._problem)
        self.open("main")

    # Pages ------------------------------------------------------------------------------

    @staticmethod
    def _page(*parts: QWidget, spacing: int = 2) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(spacing)
        for part in parts:
            column.addWidget(part)
        return page

    @staticmethod
    def _words(text: str, name: str = "note") -> QLabel:
        label = QLabel(text, objectName=name, wordWrap=True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setContentsMargins(10, 4, 10, 6)
        return label

    def _row(self, title: str, detail: str, press: str | Callable[[], None]) -> OptionRow:
        row = OptionRow(title)
        row.show_value(detail)
        if isinstance(press, str):
            row.clicked.connect(lambda: self.open(press))
        else:
            row.clicked.connect(lambda: press())
        return row

    def _main_page(self) -> QWidget:
        self._ask_row = self._row("Ask before", "", "ask")
        self._hotkey_row = self._row("Shortcut", "", "hotkey")
        self._more_row = self._row("More", "", "more")
        self._login = Switch("Open at login")
        self._login.clicked.connect(self.login_switched)

        place = QWidget()
        place.setFixedHeight(50)
        line = QHBoxLayout(place)
        line.setContentsMargins(10, 0, 10, 0)
        title = QLabel("Show WinAloftLive in")
        title.setStyleSheet("font-weight: 600;")
        line.addWidget(title, 1)
        segments = QFrame(objectName="segments")
        segments.setFixedHeight(36)
        buttons = QHBoxLayout(segments)
        buttons.setContentsMargins(3, 3, 3, 3)
        buttons.setSpacing(2)
        group = QButtonGroup(self)
        self._places: dict[str, QPushButton] = {}
        for value, name in _PLACES:
            button = self._places[value] = QPushButton(name, checkable=True)
            button.setAccessibleName(f"Show WinAloftLive in: {name}")
            button.clicked.connect(lambda _, value=value: self.place_chosen.emit(value))
            group.addButton(button)
            buttons.addWidget(button)
        line.addWidget(segments)
        return self._page(self._ask_row, self._hotkey_row, place, self._login, self._more_row)

    def _ask_page(self) -> QWidget:
        self._choices: dict[str, Choice] = {}
        for value, name, meaning, _ in ASK_CHOICES:
            choice = Choice(name, meaning, "Suggested" if value == RISKY else "")
            choice.toggled.connect(lambda on, value=value: on and self.ask_chosen.emit(value))
            self._choices[value] = choice
        self._warning = self._words(
            "A wrong click could send, buy or delete something. Stop still works at any time.",
            "warning",
        )
        return self._page(*self._choices.values(), self._warning)

    def _hotkey_page(self) -> QWidget:
        self._keys = _Keys()
        self._keys.pressed.connect(self.hotkey_pressed)
        self._keys.given_up.connect(self.end_capture)
        self._change = QPushButton("Change")
        self._change.clicked.connect(self._capture)
        note = self._words("Starts to listen, or stops everything, from any app.")
        return self._page(self._keys, note, self._change, spacing=6)

    def _more_page(self) -> QWidget:
        self._one_window = Switch("One window only", "Gemini sees just the window in front.")
        self._one_window.clicked.connect(self.one_window_switched)
        self._slower = Switch("Slower mouse", "So you can follow along.")
        self._slower.clicked.connect(self.slower_mouse_switched)
        return self._page(
            self._row("What you can say", "Quick commands that skip Gemini", "say"),
            self._row("Instructions", "How WinAloftLive should work with you", "wishes"),
            self._one_window,
            self._slower,
            self._row("Updates", "Looks only when you ask", "updates"),
            self._row("Set up again", "Change your Gemini key", self._leave_for(self.setup_wanted)),
            self._row("New conversation", "Forget what was said", self._leave_for(self.new_chat_wanted)),
            self._row("Quit WinAloftLive", "", self._leave_for(self.quit_wanted)),
        )

    def _leave_for(self, signal: object) -> Callable[[], None]:
        def leave() -> None:
            self.closed.emit()
            signal.emit()

        return leave

    def _say_page(self) -> QWidget:
        parts = [
            self._words("Type one of these in the bar. They work at once, also without internet:")
        ]
        for command, more in QUICK_COMMANDS:
            line = self._words(f"“{command}”  {more}", "content")
            line.setContentsMargins(10, 4, 10, 4)
            parts.append(line)
        parts.append(
            self._words("English, Bengali and Hindi all work. Everything else you type, and all that you say aloud, goes to Gemini.")
        )
        return self._page(*parts)

    def _wishes_page(self) -> QWidget:
        self._wishes = QPlainTextEdit(objectName="wishes")
        self._wishes.setAccessibleName("Instructions")
        self._wishes.setPlaceholderText("For example: use metric units, and keep emails short.")
        self._wishes.setTabChangesFocus(True)
        self._wishes.setFixedHeight(120)
        self._wishes.textChanged.connect(self._typed)
        self._save = QPushButton("Save", objectName="allow")
        self._save.clicked.connect(self._save_wishes)
        note = self._words("Sent to Google with your requests. Don't put passwords here.")
        return self._page(self._wishes, note, self._save, spacing=6)

    def _updates_page(self) -> QWidget:
        self._news = self._words("", "content")
        self._look = QPushButton("Check for updates")
        self._look.clicked.connect(self._press_update)
        note = self._words("This asks GitHub for the list of versions. Nothing about you is sent along.")
        return self._page(self._news, note, self._look, spacing=6)

    # Moving around ----------------------------------------------------------------------

    def open(self, name: str) -> None:
        """Show one page."""
        self.end_capture()
        self._now = name
        title, behind = _PAGES[name]
        self._title.setText(title)
        self._back.setVisible(bool(behind))
        for other, page in self._pages.items():
            page.setVisible(other == name)
        if name == "wishes":
            self._wishes.setPlainText(self._instructions)
            self._wishes.setFocus()
        self.show_problem("")

    def back(self) -> None:
        """Go one page back, or close the settings."""
        behind = _PAGES[self._now][1]
        if behind:
            self.open(behind)
        else:
            self.closed.emit()

    def hideEvent(self, event: QHideEvent) -> None:
        """Nobody can press a new shortcut now."""
        super().hideEvent(event)
        self.end_capture()

    def show_problem(self, text: str) -> None:
        """Say below the page what did not work."""
        self._problem.setText(text)
        self._problem.setVisible(bool(text))
        self.resized.emit()

    # What is set now --------------------------------------------------------------------

    def show_version(self, version: str) -> None:
        """Show the version of the app."""
        text = f"Version {version}" if version else "Unknown version"
        self._more_row.show_value(text)
        self._news.setText(f"You have {text[0].lower()}{text[1:]}.")

    def show_ask(self, value: str) -> None:
        """Show when the user is asked first."""
        choice = self._choices[value]
        choice.blockSignals(True)
        choice.setChecked(True)
        choice.blockSignals(False)
        self._ask_row.show_value(next(short for mode, _, _, short in ASK_CHOICES if mode == value))
        self._warning.setVisible(value == NEVER)
        self.resized.emit()

    def show_place(self, place: str) -> None:
        """Show where the app shows itself."""
        self._places[place].setChecked(True)

    def show_switches(self, login: bool, one_window: bool, slower_mouse: bool) -> None:
        """Show what is on."""
        self._login.setChecked(login)
        self._one_window.setChecked(one_window)
        self._slower.setChecked(slower_mouse)

    def show_instructions(self, text: str) -> None:
        """Take the saved instructions."""
        self._instructions = text

    def show_hotkey(self, keys: str) -> None:
        """Show the shortcut that works now."""
        self._hotkey = keys
        self._hotkey_row.show_value(keys.replace("+", " ") if keys else "None is free")
        if keys:
            self._keys.show_words(keys.split("+"), "key")
        else:
            self._keys.show_words(["No shortcut. Press Change."], "note")

    # What the user does -----------------------------------------------------------------

    def _capture(self) -> None:
        if self._keys.catching:
            self.end_capture()
            return
        self.capture_began.emit()
        self._keys.show_words(["Press the new shortcut…"], "note")
        self._keys.setFocus()
        self._keys.catching = True
        self._change.setText("Cancel")
        self.show_problem("")

    def end_capture(self) -> None:
        """Stop waiting for a new shortcut."""
        if self._keys.catching:
            self._keys.catching = False
            self._change.setText("Change")
            self.show_problem("")
            self.capture_ended.emit()

    def _typed(self) -> None:
        text = self._wishes.toPlainText()
        if len(text) > MAX_INSTRUCTIONS:
            self.show_problem(f"Too long: {len(text)} of {MAX_INSTRUCTIONS} characters.")
        elif self._problem.text():
            self.show_problem("")
        self._save.setEnabled(len(text) <= MAX_INSTRUCTIONS)

    def _save_wishes(self) -> None:
        self._instructions = self._wishes.toPlainText().strip()
        self.instructions_saved.emit(self._instructions)
        self.back()

    def _press_update(self) -> None:
        if self._update:
            QDesktopServices.openUrl(QUrl(self._update.page))
            return
        self._look.setEnabled(False)
        self._look.setText("Looking…")
        self.update_wanted.emit()

    def show_update(self, update: Update | None, problem: str) -> None:
        """Show what GitHub said."""
        self._update = update
        self._look.setEnabled(True)
        self._look.setText("Open the download page" if update else "Check for updates")
        if self._now == "updates":
            self.show_problem(problem)
        if update:
            self._news.setText(f"Version {update.version} is out.")
        elif not problem:
            self._news.setText(f"{self._more_row.value} is the newest.")
        self.resized.emit()
