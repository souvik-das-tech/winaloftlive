"""Puts the bar, the sound and the live session together."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import Callable, Coroutine
from logging.handlers import RotatingFileHandler
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from winaloftlive.desktop.approval import ANSWER_SECONDS
from winaloftlive.live.key import check_key, load_key, save_key
from winaloftlive.live.settings import DATA_DIR, TASKBAR, TRAY, Settings
from winaloftlive.login import open_at_login, opens_at_login
from winaloftlive.updates import find_update, version
from winaloftlive.ui.bar import Bar
from winaloftlive.ui.options import ASK_CHOICES
from winaloftlive.ui.parts import logo
from winaloftlive.ui.setup import SetupWindow
from winaloftlive.ui.window import (
    Hotkey, TaskbarButton, WorkWindow, click_through, hide_from_capture, unfit,
)  # fmt: skip

logger = logging.getLogger(__name__)

INSTANCE = "winaloftlive-bar"
HOTKEYS = ["Ctrl+Alt+Space", "Ctrl+Shift+Space", "Ctrl+Alt+L"]
#: Two seconds of sound. More would act on old words after a network hiccup.
MAX_WAITING_SOUND = 50


class Engine(QObject):
    """Runs the session on its own thread, and reports to the bar with signals."""

    state = Signal(str)
    heard = Signal(str)
    reply = Signal(str)
    step = Signal(str)
    error = Signal(str)
    listening = Signal(bool)
    level = Signal(float)
    question = Signal(str, str, bool)
    question_over = Signal()
    recording = Signal(bool)

    def __init__(self, settings: Settings, work_window: WorkWindow, bar_handle: int) -> None:
        super().__init__()
        self._settings = settings
        self._work_window = work_window
        self._bar_handle = bar_handle
        self._loop = asyncio.new_event_loop()
        self._session: Any = None
        self._speaker: Any = None
        self._microphone: Any = None
        self._waiting_sound: asyncio.Queue[bytes] = asyncio.Queue(MAX_WAITING_SOUND)
        self._answer: asyncio.Future[bool] | None = None
        self._recorder: Any = None
        self._clear_marks: Callable[[], None] = lambda: None
        self._ready = asyncio.Event()
        self._broken = ""
        self._key = ""
        self._thread = threading.Thread(target=self._run, name="live-session", daemon=True)

    def use_key(self, key: str) -> None:
        """Take the key. The first one loads the desktop tools, in the background."""
        first, self._key = not self._key, key
        if first:
            self._thread.start()
        else:
            self._submit(lambda: self._session.use_key(key))

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._build()
        except Exception as error:
            logger.exception("Could not start")
            self._broken = str(error) if isinstance(error, RuntimeError) else (
                f"WinAloftLive could not start. See {DATA_DIR / 'winaloftlive.log'}."
            )
            self.error.emit(self._broken)
        self._ready.set()
        if self._session:
            self._loop.create_task(self._pump_sound())
            self._loop.create_task(self._tick())
        self._loop.run_forever()

    def _build(self) -> None:
        # Slow imports, and the UI Automation client must not be created on the UI thread.
        from winaloftlive.desktop.service import Desktop
        from winaloftlive.desktop import pointer_overlay
        from winaloftlive.live.actions import Actions, declarations
        from winaloftlive.live.audio import Microphone, Speaker
        from winaloftlive.live.screen import Camera
        from winaloftlive.live.session import LiveSession
        from winaloftlive.tools import build_toolbox
        from winaloftlive.workflow.recorder import recorder

        desktop = Desktop()
        toolbox = build_toolbox(lambda: desktop)
        camera = Camera(self._work_window.current, lambda: self._settings.one_window)
        actions = Actions(
            toolbox,
            desktop,
            ask=self._ask_user,
            ask_before=lambda: self._settings.ask_before,
            before_input=self._work_window.give_back_focus,
            clear_way=lambda points: click_through(self._bar_handle, points),
            grab=camera.grab,
            one_window=lambda: self._settings.one_window,
            slow=lambda: self._settings.slower_mouse,
        )
        self._clear_marks = pointer_overlay.clear_marks
        self._recorder = recorder
        recorder.on_change = self._recording_changed
        self._speaker = Speaker()
        self._microphone = Microphone(self._take_sound)
        self._session = LiveSession(
            key=self._key,
            model=self._settings.model,
            actions=actions,
            tools=declarations(toolbox),
            camera=camera,
            listener=self,
            silence_ms=self._settings.silence_ms,
            wishes=lambda: self._settings.instructions,
        )

    # From the UI thread -----------------------------------------------------------------

    def _submit(self, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        async def run() -> None:
            await self._ready.wait()
            if not self._session:
                self.error.emit(self._broken)
                self.state.emit("idle")
                return
            try:
                await work()
            except Exception:
                logger.exception("A request broke")
                self.error.emit("Something went wrong. Ask again.")
                await self._session.stop()

        asyncio.run_coroutine_threadsafe(run(), self._loop)

    def ask(self, text: str) -> None:
        """Send a typed request."""
        self._clear_marks()
        self._submit(lambda: self._session.ask(text))

    def listen(self) -> None:
        """Start to listen."""
        self._submit(lambda: self._session.listen())

    def stop(self) -> None:
        """Stop everything."""
        self._clear_marks()
        self._submit(lambda: self._session.stop())

    def new_chat(self) -> None:
        """Forget what was said."""

        async def forget() -> None:
            await self._session.stop()
            self._session.forget()
            await self._session.close()

        self._submit(forget)

    def renew(self) -> None:
        """Let changed instructions count from the next request on."""
        if self._session:
            self._submit(lambda: self._session.renew())

    def finish_recording(self) -> None:
        """The user has shown everything."""
        if self._recorder:
            self._recorder.finish()

    def cancel_recording(self) -> None:
        """Stop watching and forget what was shown."""
        if self._recorder:
            self._recorder.finish()
            self._loop.call_soon_threadsafe(
                lambda: self._loop.create_task(asyncio.to_thread(self._recorder.stop))
            )

    def _recording_changed(self, recording: bool) -> None:
        """Runs on the thread of the recording."""
        self.recording.emit(recording)
        if not recording and not self._recorder.finished:
            self.error.emit("The recording ended by itself. Say that you are done to use it.")

    def hush(self) -> None:
        """Cut off the spoken reply."""
        if self._speaker:
            self._speaker.silence()

    def answer(self, allowed: bool) -> None:
        """Pass on the answer to a question."""
        self._loop.call_soon_threadsafe(self._give, allowed)

    def _give(self, allowed: bool) -> None:
        if self._answer and not self._answer.done():
            self._answer.set_result(allowed)

    def shut_down(self) -> None:
        """End the session before the app quits."""
        if self._session:
            try:
                asyncio.run_coroutine_threadsafe(self._session.close(), self._loop).result(3)
            except Exception:
                logger.info("The session did not close in time")
        if self._speaker:
            self._speaker.close()

    # Sound ------------------------------------------------------------------------------

    def _take_sound(self, pcm: bytes) -> None:
        """Runs on the sound driver's thread."""
        from winaloftlive.live.audio import loudness

        if self._speaker.playing:
            # Without this, Gemini hears itself through the speakers and interrupts itself.
            pcm = bytes(len(pcm))
        self.level.emit(loudness(pcm))

        def add() -> None:
            if self._waiting_sound.full():
                self._waiting_sound.get_nowait()
            self._waiting_sound.put_nowait(pcm)

        self._loop.call_soon_threadsafe(add)

    async def _pump_sound(self) -> None:
        while True:
            pcm = await self._waiting_sound.get()
            await self._session.sound(pcm)

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(5)
            await self._session.tick()

    async def _open_microphone(self) -> None:
        try:
            await asyncio.to_thread(self._microphone.start)
        except RuntimeError as error:
            await self._session.stop()
            logger.warning("Shown to the user: %s", error)
            self.error.emit(str(error))
            return
        if not self._session.listening:
            await asyncio.to_thread(self._microphone.stop)

    async def _ask_user(self, question: Any) -> str:
        from winaloftlive.live.answer import SpokenAnswer

        self._answer = self._loop.create_future()
        spoken = SpokenAnswer(question.voice, self._give)
        self._session.take_words = spoken.add
        self.question.emit(question.title, question.text(), question.voice)
        try:
            return "allow" if await asyncio.wait_for(self._answer, ANSWER_SECONDS) else "deny"
        except TimeoutError:
            return "timeout"
        finally:
            self._answer = None
            self._session.take_words = None
            spoken.close()
            self.question_over.emit()

    # From the session -------------------------------------------------------------------

    def on_state(self, state: str) -> None:
        """See ``Listener``."""
        self.state.emit(state)

    def on_heard(self, text: str) -> None:
        """See ``Listener``."""
        self.heard.emit(text)

    def on_reply(self, text: str, final: bool) -> None:
        """See ``Listener``."""
        self.reply.emit(text)

    def on_step(self, text: str) -> None:
        """See ``Listener``."""
        self.step.emit(text)

    def on_error(self, text: str) -> None:
        """See ``Listener``."""
        self.error.emit(text)

    def on_voice(self, pcm: bytes) -> None:
        """See ``Listener``."""
        if self._settings.voice_replies:
            try:
                self._speaker.play(pcm)
            except Exception:
                logger.warning("The speaker did not open", exc_info=True)

    def on_hush(self) -> None:
        """See ``Listener``."""
        self._speaker.silence()

    def on_listening(self, listening: bool) -> None:
        """See ``Listener``."""
        self.listening.emit(listening)
        if listening:
            self._loop.create_task(self._open_microphone())
        else:
            self._loop.create_task(asyncio.to_thread(self._microphone.stop))


class App(QObject):
    """The running app."""

    _looked_for_update = Signal(object, str)

    def __init__(self, qt: QApplication) -> None:
        super().__init__()
        self._qt = qt
        self._settings = Settings.load()
        self._work_window = WorkWindow()
        self._work_window.look()
        self.bar = Bar()
        handle = int(self.bar.winId())
        hide_from_capture(handle)
        self.engine = Engine(self._settings, self._work_window, handle)
        self._connect()
        self._look = QTimer(self, interval=250)
        self._look.timeout.connect(self._work_window.look)
        self._look.start()
        self._hotkey = Hotkey(self.toggle)
        qt.installNativeEventFilter(self._hotkey)
        self._hotkey.register([self._settings.hotkey, *HOTKEYS])
        self._tray = self._build_tray()
        self._taskbar = TaskbarButton(QIcon(logo(256)))
        self._taskbar.pressed.connect(self.bring_up)
        self._taskbar.closed.connect(self.quit)
        self.bar.show_voice(self._settings.voice_replies)
        self._fill_options()
        self._show_places()
        self.bar.place(self._settings.bar_x, self._settings.bar_y)
        self._setup = SetupWindow(lambda key: check_key(key, self._settings.model))
        hide_from_capture(int(self._setup.winId()))
        self._setup.ready.connect(self._take_key)
        key = load_key()
        self._has_key = bool(key)
        if key:
            self.engine.use_key(key)

    def _connect(self) -> None:
        engine, bar = self.engine, self.bar
        engine.state.connect(bar.show_state)
        engine.heard.connect(bar.show_heard)
        engine.reply.connect(bar.show_reply)
        engine.step.connect(bar.show_step)
        engine.error.connect(self._show_error)
        engine.listening.connect(bar.show_listening)
        engine.level.connect(bar.show_level)
        engine.question.connect(bar.show_question)
        engine.question_over.connect(bar.close_question)
        engine.recording.connect(bar.show_recording)
        bar.asked.connect(self._ask)
        bar.mic_pressed.connect(self._listen)
        bar.stop_pressed.connect(engine.stop)
        bar.answered.connect(self._answer)
        bar.voice_toggled.connect(self._toggle_voice)
        options = bar.options
        options.ask_chosen.connect(self._set_ask)
        options.place_chosen.connect(self._set_place)
        options.login_switched.connect(self._set_login)
        options.one_window_switched.connect(lambda on: self._change(one_window=on))
        options.slower_mouse_switched.connect(lambda on: self._change(slower_mouse=on))
        options.instructions_saved.connect(self._set_instructions)
        options.capture_began.connect(self._release_hotkey)
        options.capture_ended.connect(self._restore_hotkey)
        options.hotkey_pressed.connect(self._try_hotkey)
        options.update_wanted.connect(self._look_for_update)
        options.setup_wanted.connect(self._open_setup)
        options.new_chat_wanted.connect(self._new_chat)
        options.quit_wanted.connect(self.quit)
        self._looked_for_update.connect(options.show_update)
        bar.moved.connect(self._save_place)
        bar.recording_done.connect(self._recorded)
        bar.hidden.connect(engine.cancel_recording)
        bar.hidden.connect(self._work_window.give_back_focus)

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(QIcon(logo(64)), self)
        self._menu = menu = QMenu()
        menu.addAction("Show bar", self.bring_up)
        menu.addAction("New conversation", self._new_chat)
        menu.addSeparator()
        self._voice_action = QAction("Spoken replies", menu, checkable=True)
        self._voice_action.setChecked(self._settings.voice_replies)
        self._voice_action.triggered.connect(self._toggle_voice)
        menu.addAction(self._voice_action)
        ask = menu.addMenu("Ask before")
        group = QActionGroup(ask)
        self._ask_actions: dict[str, QAction] = {}
        for value, words, *_ in ASK_CHOICES:
            action = self._ask_actions[value] = QAction(words, group, checkable=True)
            action.setChecked(self._settings.ask_before == value)
            action.triggered.connect(lambda _, value=value: self._set_ask(value))
            ask.addAction(action)
        menu.addSeparator()
        menu.addAction("Gemini key…", self._open_setup)
        menu.addAction("Quit", self.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_clicked)
        return tray

    def _tray_clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.bring_up()

    def bring_up(self) -> None:
        """Show the bar, or the setup while there is no key."""
        if self._has_key:
            self.bar.bring_up()
        else:
            self._open_setup()

    def _open_setup(self) -> None:
        self._setup.bring_up()

    def _take_key(self, key: str) -> None:
        try:
            save_key(key)
        except Exception:
            logger.warning("The key could not be saved", exc_info=True)
            self._show_error("The key works, but could not be saved. You will be asked again.")
        self._has_key = True
        self.engine.use_key(key)
        self._setup.close()
        self.bar.bring_up()

    def _show_error(self, text: str) -> None:
        self.bar.show()
        self.bar.show_error(text)

    def _ask(self, text: str) -> None:
        self._work_window.give_back_focus()
        self.engine.ask(text)

    def _listen(self) -> None:
        self._work_window.give_back_focus()
        self.engine.listen()

    def _answer(self, allowed: bool) -> None:
        self._work_window.give_back_focus()
        self.engine.answer(allowed)

    def _recorded(self) -> None:
        self.engine.finish_recording()
        self._ask("I have finished showing the steps. Answer in the language we spoke before.")

    def _new_chat(self) -> None:
        self.engine.cancel_recording()
        self.engine.new_chat()
        self.bar.dismiss()

    def toggle(self) -> None:
        """The global shortcut: stop if anything is going on, otherwise listen."""
        if not self._has_key:
            self._open_setup()
            return
        if self.bar.busy or self.bar.listening:
            self.engine.stop()
            return
        self._work_window.look()
        self.bar.bring_up()
        self.engine.listen()

    def _toggle_voice(self) -> None:
        on = self._settings.voice_replies = not self._settings.voice_replies
        self._voice_action.setChecked(on)
        self.bar.show_voice(on)
        if not on:
            self.engine.hush()
        self._save()

    def _set_ask(self, value: str) -> None:
        self._settings.ask_before = value
        self._ask_actions[value].setChecked(True)
        self.bar.options.show_ask(value)
        self._save()

    def _change(self, **values: Any) -> None:
        for name, value in values.items():
            setattr(self._settings, name, value)
        self._save()

    def _fill_options(self) -> None:
        """Show what is set now."""
        options, settings = self.bar.options, self._settings
        options.show_version(version())
        options.show_ask(settings.ask_before)
        options.show_place(settings.show_in)
        options.show_switches(opens_at_login(), settings.one_window, settings.slower_mouse)
        options.show_instructions(settings.instructions)
        self._show_hotkey()

    def _show_places(self) -> None:
        place = self._settings.show_in
        self._tray.setVisible(place != TASKBAR)
        if place == TRAY:
            self._taskbar.hide()
        else:
            self._taskbar.showMinimized()

    def _set_place(self, place: str) -> None:
        self._change(show_in=place)
        self._show_places()

    def _set_login(self, on: bool) -> None:
        try:
            open_at_login(on)
        except Exception:
            logger.warning("The Startup shortcut could not be changed", exc_info=True)
            self.bar.options.show_problem("Windows did not allow this change.")
        self.bar.options.show_switches(
            opens_at_login(), self._settings.one_window, self._settings.slower_mouse
        )

    def _set_instructions(self, text: str) -> None:
        self._change(instructions=text)
        self.engine.renew()

    def _show_hotkey(self) -> None:
        keys = self._hotkey.current or ""
        self._tray.setToolTip("WinAloftLive" + (f" ({keys})" if keys else ""))
        self.bar.options.show_hotkey(keys)

    def _release_hotkey(self) -> None:
        """Otherwise pressing the present shortcut would start to listen."""
        self._hotkey.release()

    def _restore_hotkey(self) -> None:
        if not self._hotkey.current:
            self._hotkey.register([self._settings.hotkey, *HOTKEYS])
        self._show_hotkey()

    def _try_hotkey(self, keys: str) -> None:
        problem = unfit(keys)
        if not problem and not self._hotkey.register([keys]):
            problem = f"Another program already uses {keys}. Try another."
        if problem:
            self.bar.options.show_problem(problem)
            return
        self._change(hotkey=keys)
        self.bar.options.end_capture()

    def _look_for_update(self) -> None:
        def look() -> None:
            found, problem = None, ""
            try:
                found = find_update()
            except Exception as error:
                logger.info("Looking for an update failed: %s", type(error).__name__)
                problem = "Could not reach GitHub. Check the internet and try again."
            try:
                self._looked_for_update.emit(found, problem)
            except RuntimeError:
                pass  # The app has quit meanwhile.

        threading.Thread(target=look, name="update-check", daemon=True).start()

    def _save_place(self, x: int, y: int) -> None:
        self._settings.bar_x, self._settings.bar_y = x, y
        self._save()

    def _save(self) -> None:
        try:
            self._settings.save()
        except OSError:
            logger.warning("Could not save the settings", exc_info=True)

    def quit(self) -> None:
        """Let go of everything and leave."""
        self._hotkey.release()
        self._tray.hide()
        self._taskbar.closed.disconnect(self.quit)
        self.bar.hide()
        self.engine.cancel_recording()
        self.engine.shut_down()
        self._qt.quit()


def _tell_other_instance(message: bytes, wait: int = 0) -> bool:
    """Tell an app that already runs to ``show`` itself or to ``quit``.

    Returns:
        Whether there was one. With ``wait``, after it has gone or that many milliseconds.
    """
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE)
    if not socket.waitForConnected(400):
        return False
    socket.write(message)
    socket.waitForBytesWritten(400)
    if wait:
        socket.waitForDisconnected(wait)
    socket.disconnectFromServer()
    return True


def _start_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        DATA_DIR / "winaloftlive.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    # Their details can hold the key or what is on the screen.
    for name in ("websockets", "comtypes", "PIL", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    sys.excepthook = lambda *details: logger.critical("Crashed", exc_info=details)


def _listen_to_other_instances(app: App) -> None:
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def connected() -> None:
        socket = server.nextPendingConnection()

        def read() -> None:
            message = bytes(socket.readAll().data())
            if message == b"quit":
                app.quit()
            elif message:
                app.bring_up()

        socket.disconnected.connect(socket.deleteLater)
        socket.readyRead.connect(read)
        read()

    server.newConnection.connect(connected)
    if not server.listen(INSTANCE):
        logger.warning("Could not listen for a second start: %s", server.errorString())


def quit_other() -> int:
    """End an app that already runs. The installer uses this before it changes files."""
    qt = QCoreApplication(sys.argv)
    _tell_other_instance(b"quit", wait=10_000)
    qt.quit()
    return 0


def run() -> int:
    """Run the app until the user quits it."""
    _start_logging()
    qt = QApplication(sys.argv)
    qt.setApplicationName("WinAloftLive")
    qt.setWindowIcon(QIcon(logo(256)))
    qt.setQuitOnLastWindowClosed(False)
    if _tell_other_instance(b"show"):
        return 0
    app = App(qt)
    _listen_to_other_instances(app)
    app.bring_up()
    return qt.exec()
