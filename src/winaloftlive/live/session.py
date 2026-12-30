"""The conversation with Gemini Live: sound and pictures go up, words and actions come back.

Parts of the setup message and of the turn handling are adapted from Opensky
(MIT, Copyright (c) 2026 Saad Kamal and Opensky contributors); see THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from winaloftlive.live.actions import Actions, describe
from winaloftlive.live.prompt import (
    ASK_AGAIN, NEXT_STEP, NO_CHANGE, NO_CHANGE_YET, NOT_SENT, SAME_AGAIN, SAME_PICTURE,
    instructions,
)  # fmt: skip
from winaloftlive.live import check, local
from winaloftlive.live.screen import Camera, Frame

logger = logging.getLogger(__name__)

URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
FRAME_SECONDS = 1.0
#: Silence from Gemini after which a request counts as lost.
ANSWER_SECONDS = 40.0
#: Steps in one request before the user has to look and say "go on".
MAX_ROUNDS = 40
#: Steps that Gemini may add while the first ones of the same message still run.
MAX_CALLS = 8
#: The transcript of a spoken request counts as complete after this long without more of it.
HEARD_SECONDS = 0.5
#: A picture in a message costs 560 tokens in medium and 1120 in high. A video picture costs 70
#: in low and medium, too few to hit a small button, and 280 in high.
MEDIUM, HIGH = "MEDIA_RESOLUTION_MEDIUM", "MEDIA_RESOLUTION_HIGH"
#: After these, Gemini often aims at something small next.
_CLOSE_LOOKS = frozenset({"Snapshot", "ShowNumbers", "Click", "BackgroundClick"})
#: Listening ends by itself after this long without a word.
QUIET_SECONDS = 180.0
#: Silence after which Gemini takes a spoken request as complete.
SILENCE_MS = 500
_SILENCE_RANGE = 200, 3000
#: An idle connection is closed after this long.
IDLE_SECONDS = 120.0


class Listener(Protocol):
    """What the session tells the bar. Called on the session's thread."""

    def on_state(self, state: str) -> None:
        """One of idle, connecting, listening, thinking or working."""

    def on_heard(self, text: str) -> None:
        """The words understood so far."""

    def on_reply(self, text: str, final: bool) -> None:
        """The answer so far."""

    def on_step(self, text: str) -> None:
        """What is being done right now."""

    def on_error(self, text: str) -> None:
        """Something the user should know."""

    def on_voice(self, pcm: bytes) -> None:
        """Spoken reply, 24 kHz."""

    def on_hush(self) -> None:
        """Stop the spoken reply."""

    def on_listening(self, listening: bool) -> None:
        """The microphone should be open or closed."""


def _is_visible_click(name: str, args: dict[str, Any]) -> bool:
    """Return whether the picture should change after this call."""
    if name == "BackgroundClick":
        # The window may be covered, and then the picture shows nothing.
        return args.get("window_name") is None and args.get("label") is None
    return name == "MultiSelect" or (name == "Click" and args.get("clicks", 1) != 0)


class SessionError(Exception):
    """The connection cannot be made. The message is for the user."""


@dataclass
class Turn:
    """One request, from the first word to the final answer."""

    asked: str = ""
    heard: str = ""
    reply: str = ""
    #: When the last words arrived.
    heard_at: float = 0.0
    rounds: int = 0
    lost: int = 0
    idle_repeats: int = 0
    #: Anything came back since the last picture.
    answered: bool = False
    #: The next turnComplete only closes the message that asked for a step.
    tool_turn: bool = False
    #: Our own picture can cut Gemini off in the middle of a sentence. Nobody spoke then.
    handed: bool = False
    #: The owner answered a question aloud. Whatever Gemini says to that is not a reply.
    muted: bool = False
    #: Gemini has begun to say something to that, and has not ended it yet.
    echo: bool = False
    #: Gemini was cut off. The turnComplete of that message is still to come.
    cut: bool = False
    pending: set[str] = field(default_factory=set)
    calls: list[dict[str, Any]] = field(default_factory=list)
    #: The steps run, and more of the same message can still join them.
    open: bool = False
    last_calls: list[Any] = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task[None] | None = None

    @property
    def said(self) -> str:
        """The reply without the notes to itself that Gemini sometimes lets slip."""
        return self.reply.partition("_thought")[0].strip()


def _closing_words(error: ConnectionClosed, model: str) -> str:
    close = error.rcvd
    reason = (close.reason if close else "") or ""
    lowered = reason.lower()
    if any(word in lowered for word in ("quota", "exhausted", "rate limit", "429")):
        return "The Gemini quota is used up. Try again later."
    if "api key" in lowered or "permission" in lowered:
        return f"Google did not accept the key for {model}. Change it with Settings > More > Set up again."
    if close and close.code in (1007, 1008):
        return f"Gemini refused the request: {reason[:160]}"
    return "The connection to Gemini broke off. Ask again."


class LiveSession:
    """One user, one conversation. Every method runs on the session's event loop."""

    def __init__(
        self, *, key: str, model: str, actions: Actions, tools: list[dict[str, Any]],
        camera: Camera, listener: Listener, silence_ms: int = SILENCE_MS,
        wishes: Callable[[], str] = lambda: "",
    ) -> None:
        low, high = _SILENCE_RANGE
        self._silence_ms = min(high, max(low, silence_ms))
        self._wishes = wishes
        self._key = key
        self._model = model
        self._actions = actions
        self._tools = tools
        self._camera = camera
        self._ui = listener
        self._ws: ClientConnection | None = None
        self._ready = asyncio.Event()
        self._connecting = asyncio.Lock()
        self._reader: asyncio.Task[None] | None = None
        self._streamer: asyncio.Task[None] | None = None
        self._deadline: asyncio.TimerHandle | None = None
        self._handle: str | None = None
        self._renew = False
        self._turn: Turn | None = None
        self._frame: Frame | None = None
        #: The last thing Gemini saw, if that was a picture in a message, and its resolution.
        self._shown: tuple[Frame, str] | None = None
        #: Off after Gemini has refused a connection that used it. Every picture is sharp then.
        self._adaptive = True
        #: A request ended here before Gemini closed its message. That end must not close the next.
        self._owed_end = False
        #: Somebody speaks, so the live picture is needed now, and sharp.
        self._look_now = asyncio.Event()
        self._seen: set[str] = set()
        self._recent: deque[tuple[str, str]] = deque(maxlen=6)
        self._last_activity = time.monotonic()
        #: Somebody started to speak, or something made a noise. Words tell which.
        self._new_speech = False
        self.listening = False
        #: Takes the words that are said while a question is open.
        self.take_words: Callable[[str], None] | None = None

    async def use_key(self, key: str) -> None:
        """Take another key from the next connection on."""
        await self.stop()
        self._key = key
        self._handle = None  # It belongs to the project of the old key.
        await self.close()

    async def renew(self) -> None:
        """Connect again before the next request, so that changed wishes count."""
        self._handle = None
        self._renew = True
        await self._renew_if_idle()

    # Connection -------------------------------------------------------------------------

    def _setup(self) -> dict[str, Any]:
        return {
            "setup": {
                "model": f"models/{self._model}",
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    # For pictures that do not say it themselves.
                    "mediaResolution": HIGH,
                },
                "systemInstruction": {
                    "parts": [
                        {
                            "text": instructions(
                                [] if self._handle else list(self._recent), self._wishes()
                            )
                        }
                    ]
                },
                # Alone, "Allow" is often heard as "Hello".
                "inputAudioTranscription": {"adaptationPhrases": ["Allow", "No"]},
                "outputAudioTranscription": {},
                "realtimeInputConfig": {
                    "automaticActivityDetection": {"silenceDurationMs": self._silence_ms}
                },
                "contextWindowCompression": {"slidingWindow": {}},
                "sessionResumption": {"handle": self._handle} if self._handle else {},
                "tools": [{"functionDeclarations": self._tools}],
            }
        }

    async def _open(self) -> None:
        async with self._connecting:
            if self._ws and self._ready.is_set():
                return
            self._show("connecting")
            self._ready.clear()
            try:
                ws = await connect(
                    URL,
                    additional_headers={"x-goog-api-key": self._key},
                    max_size=None,
                    compression=None,
                    open_timeout=12,
                )
            except InvalidStatus as error:
                status = error.response.status_code
                raise SessionError(
                    {
                        400: "Google did not accept the request. Check the key with Settings > More > Set up again.",
                        401: "Google did not accept the key. Change it with Settings > More > Set up again.",
                        403: f"This key may not use {self._model}.",
                        429: "The Gemini quota is used up. Try again later.",
                    }.get(status, f"Gemini is not available right now ({status}).")
                ) from None
            except (OSError, TimeoutError, WebSocketException) as error:
                logger.info("Connecting failed: %s", type(error).__name__)
                raise SessionError("Could not reach Gemini. Check the internet.") from None
            self._ws = ws
            closed: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self._reader = asyncio.create_task(self._read(ws, closed))
            await ws.send(json.dumps(self._setup()))
            ready = asyncio.create_task(self._ready.wait())
            try:
                await asyncio.wait({ready, closed}, timeout=15, return_when="FIRST_COMPLETED")
            finally:
                ready.cancel()
            if not self._ready.is_set():
                # A handle that Google no longer knows must not block every later try.
                self._handle = None
                await self._close()
                raise SessionError(closed.result() if closed.done() else "Gemini did not answer.")

    async def _close(self) -> None:
        ws, self._ws = self._ws, None
        self._ready.clear()
        self._shown = None
        self._owed_end = False
        if self._streamer:
            self._streamer.cancel()
            self._streamer = None
        if ws:
            await ws.close()

    async def _send(self, message: dict[str, Any]) -> None:
        ws = self._ws
        if ws:
            try:
                await ws.send(json.dumps(message))
            except ConnectionClosed:
                pass  # The reader sees it too, and reports it.

    async def _read(self, ws: ClientConnection, closed: asyncio.Future[str]) -> None:
        words = "The connection to Gemini broke off. Ask again."
        try:
            async for raw in ws:
                if ws is not self._ws:
                    return
                message = json.loads(raw)
                if "setupComplete" in message:
                    self._ready.set()
                    continue
                try:
                    await self._receive(message)
                except Exception:
                    logger.exception("Could not handle a message")
        except ConnectionClosed as error:
            words = _closing_words(error, self._model)
            logger.info("Closed: %s", error.rcvd)
            if (
                ws is self._ws and self._ready.is_set() and self._adaptive
                and error.rcvd and error.rcvd.code == 1007
            ):  # fmt: skip
                logger.warning("Every picture is sent in high resolution from now on")
                self._adaptive = False
        if not closed.done():
            closed.set_result(words)
        if ws is not self._ws:
            return
        was_ready = self._ready.is_set()
        await self._close()
        if not was_ready:
            return
        if self._turn or words != "The connection to Gemini broke off. Ask again.":
            await self._fail(words)
        elif self.listening:
            await self._resume_listening()
        else:
            self._show("idle")

    async def _resume_listening(self) -> None:
        try:
            await self._open()
        except SessionError as error:
            await self._fail(str(error))
            return
        self._stream()
        self._show("listening")

    async def _fail(self, words: str) -> None:
        logger.warning("Shown to the user: %s", words)
        self._drop_turn()
        self._stop_listening()
        await self._close()
        self._ui.on_error(words)
        self._show("idle")

    # What the user does -----------------------------------------------------------------

    async def ask(self, text: str) -> None:
        """Send a typed request together with the screen as it is now."""
        interrupts = self._turn is not None
        self._drop_turn()
        self._ui.on_hush()
        # After an interruption Gemini may still be busy, so it should hear the new request.
        command = None if interrupts else local.parse(text)
        if command and await self._quick(text, command):
            return
        turn = self._begin(asked=text)
        # The request that this one replaces ends with an "interrupted" of its own.
        turn.handed = interrupts
        try:
            await self._open()
            frame = await asyncio.to_thread(self._camera.grab)
        except SessionError as error:
            if self._turn is turn:
                await self._fail(str(error))
            return
        if self._turn is not turn:
            return
        self._show("thinking")
        self._expect_answer()
        await self._send_turn(text, frame)

    async def _quick(self, text: str, command: local.Command) -> bool:
        """Do a simple command without Gemini. Return False if Gemini has to do it."""
        turn = self._begin(asked=text)
        self._cancel_deadline()  # A question may stay open for longer.
        turn.pending = {"local"}
        turn.task = asyncio.current_task()
        self._show("working")
        reply = await self._actions.quick(command, turn.stop)
        if self._turn is not turn:
            return True
        if reply is None:
            self._turn = None
            return False
        self._finish(turn, reply)
        return True

    async def listen(self) -> None:
        """Open the microphone and start the live picture."""
        if self.listening:
            return
        self.listening = True
        self._last_activity = time.monotonic()
        self._ui.on_listening(True)
        try:
            await self._open()
        except SessionError as error:
            await self._fail(str(error))
            return
        if self.listening:
            self._stream()
            if not self._turn:
                self._show("listening")

    async def stop(self) -> None:
        """Stop everything at once: the work, the voice and the microphone."""
        busy = self._turn is not None
        self._drop_turn()
        self._stop_listening()
        self._ui.on_hush()
        if busy:
            # Gemini may still send steps of the stopped request. A new connection cannot.
            self._handle = None
            await self._close()
        self._show("idle")

    async def sound(self, pcm: bytes) -> None:
        """Pass on 40 ms from the microphone."""
        if self.listening and self._ready.is_set():
            data = base64.b64encode(pcm).decode("ascii")
            await self._send(
                {"realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=16000", "data": data}}}
            )

    async def tick(self) -> None:
        """Close what nobody uses. Call every few seconds."""
        if self._turn:
            return
        quiet = time.monotonic() - self._last_activity
        if self.listening and quiet > QUIET_SECONDS:
            self._stop_listening()
            self._show("idle")
        elif not self.listening and self._ws and self._ready.is_set() and quiet > IDLE_SECONDS:
            await self._close()

    async def close(self) -> None:
        """End the conversation."""
        self._drop_turn()
        self._stop_listening()
        await self._close()

    def forget(self) -> None:
        """Start the next request without what was said before."""
        self._handle = None
        self._recent.clear()

    # The live picture -------------------------------------------------------------------

    def _stream(self) -> None:
        if self._streamer is None or self._streamer.done():
            self._streamer = asyncio.create_task(self._stream_screen())

    async def _stream_screen(self) -> None:
        sent: Frame | None = None
        sent_in = ""
        while self.listening and self._ws:
            started = time.monotonic()
            self._look_now.clear()
            try:
                frame = await asyncio.to_thread(self._camera.grab)
            except Exception:
                # The lock screen and UAC prompts cannot be captured.
                logger.debug("No picture", exc_info=True)
            else:
                # While a step runs, its own picture follows, in order with the result.
                busy = self._turn and self._turn.pending
                # What Gemini aims from has to be sharp. Until somebody speaks, it only watches.
                wanted = HIGH if self._turn or self._new_speech or not self._adaptive else MEDIUM
                if not busy and (
                    not frame.looks_like(sent) or (wanted == HIGH and sent_in != HIGH)
                ):
                    data = await asyncio.to_thread(lambda frame=frame: frame.data)
                    # A step can have begun meanwhile.
                    if not (self._turn and self._turn.pending):
                        message = {"video": {"mimeType": "image/jpeg", "data": data}}
                        if self._adaptive:
                            message["mediaResolution"] = {"level": wanted}
                        await self._send({"realtimeInput": message})
                        sent, sent_in = frame, wanted
                        self._frame, self._shown = frame, None
            pause = max(0.1, FRAME_SECONDS - (time.monotonic() - started))
            try:
                await asyncio.wait_for(self._look_now.wait(), pause)
            except TimeoutError:
                pass

    # Turns ------------------------------------------------------------------------------

    def _show(self, state: str) -> None:
        self._ui.on_state(state)

    def _begin(self, asked: str = "") -> Turn:
        self._turn = turn = Turn(asked=asked, cut=self._owed_end)
        self._owed_end = False
        self._last_activity = time.monotonic()
        self._show("thinking")
        self._expect_answer()
        return turn

    def _drop_turn(self) -> None:
        turn, self._turn = self._turn, None
        self._cancel_deadline()
        if turn:
            turn.stop.set()
            if turn.task and turn.task is not asyncio.current_task():
                turn.task.cancel()

    def _stop_listening(self) -> None:
        if self.listening:
            self.listening = False
            self._ui.on_listening(False)
        if self._streamer:
            self._streamer.cancel()
            self._streamer = None

    def _cancel_deadline(self) -> None:
        if self._deadline:
            self._deadline.cancel()
            self._deadline = None

    def _expect_answer(self) -> None:
        self._cancel_deadline()
        turn = self._turn

        def expire() -> None:
            if turn and self._turn is turn:
                if not (turn.asked or turn.heard.strip()):
                    self._dismiss()  # Only a noise.
                    return
                asyncio.ensure_future(self._fail("Gemini took too long. Ask again."))

        self._deadline = asyncio.get_running_loop().call_later(ANSWER_SECONDS, expire)

    async def _send_turn(
        self, text: str, frame: Frame, level: str = HIGH, repeat: bool = True
    ) -> None:
        """Send words together with a picture.

        Args:
            text: The words.
            frame: The picture.
            level: How closely Gemini looks at it.
            repeat: Whether to send a picture again that is exactly the last one.
        """
        turn, shown = self._turn, self._shown
        if not repeat and shown and frame.is_same_picture(shown[0]) and level in (shown[1], MEDIUM):
            self._frame = frame
            parts: list[dict[str, Any]] = [{"text": f"{SAME_PICTURE} {text}"}]
        else:
            data = await asyncio.to_thread(lambda: frame.data)
            if self._turn is not turn:
                return
            self._frame, self._shown = frame, (frame, level)
            picture: dict[str, Any] = {"inlineData": {"mimeType": "image/jpeg", "data": data}}
            if self._adaptive:
                picture["mediaResolution"] = {"level": level}
            parts = [picture, {"text": text}]
        await self._send(
            {
                "clientContent": {
                    "turns": [{"role": "user", "parts": parts}],
                    "turnComplete": True,
                }
            }
        )

    def _dismiss(self) -> None:
        """End a request without an answer."""
        self._drop_turn()
        self._show("listening" if self.listening else "idle")

    def _sound_began(self) -> None:
        """Speech or noise. Be quiet, but keep working until there are words."""
        self._new_speech = True
        self._look_now.set()
        self._last_activity = time.monotonic()
        self._ui.on_hush()
        turn = self._turn
        if turn is None or turn.pending:
            return
        if turn.answered and turn.said:
            # Cut off while answering. What was said so far is the answer.
            self._finish(turn, turn.said)
        else:
            # If it was only a noise, the request is asked again when Gemini ends its turn.
            turn.answered = turn.tool_turn = False

    async def _replace_turn(self) -> None:
        """The user said something new: drop the work and tell Gemini how far it got."""
        turn = self._turn
        open_calls = list(turn.calls) if turn and turn.pending else []
        self._drop_turn()
        if open_calls:
            # A call without a result looks like a technical failure to Gemini.
            words = "Stopped halfway: the owner said something new. Follow that instead."
            await self._send_results([(call, words) for call in open_calls])
        self._begin()

    async def _receive(self, message: dict[str, Any]) -> None:
        if update := message.get("sessionResumptionUpdate"):
            self._handle = update.get("newHandle") if update.get("resumable") else None
        if "goAway" in message:
            self._renew = True
        content = message.get("serverContent") or {}
        activity = (message.get("voiceActivity") or {}).get("type")
        started = activity == "ACTIVITY_START"
        turn = self._turn
        if content.get("interrupted") and not started and turn and turn.handed:
            turn.reply = ""
            turn.muted = turn.echo = False
            turn.cut = True
            if content.get("turnComplete"):
                turn.cut = turn.tool_turn = turn.handed = turn.answered = False
            return
        if started or (content.get("interrupted") and self.listening):
            self._sound_began()
            if not content.get("turnComplete"):
                return

        heard = (content.get("inputTranscription") or {}).get("text") or ""
        if heard.strip() and self.listening and self.take_words and self._turn:
            self._last_activity = time.monotonic()
            self._new_speech = False
            self._turn.muted = True
            self.take_words(heard)
            heard = ""
        elif heard.strip() and self.listening:
            if self._turn is None:
                self._begin()
            elif self._new_speech and (self._turn.heard.strip() or self._turn.asked):
                await self._replace_turn()
            self._new_speech = False
        elif activity == "ACTIVITY_END" and self.listening and self._turn is None:
            # The answer can come before the transcript of what was said.
            self._begin()
        turn = self._turn
        # Without a request, nothing that arrives may touch the computer.
        if turn is None:
            if content.get("turnComplete"):
                self._owed_end = False
            await self._renew_if_idle()
            return
        if heard and self.listening:
            turn.heard += heard
            turn.heard_at = time.monotonic()
            self._last_activity = time.monotonic()
            self._ui.on_heard(turn.heard.strip())

        calls = (message.get("toolCall") or {}).get("functionCalls")
        words = (content.get("outputTranscription") or {}).get("text")
        if turn.muted and (words or content.get("modelTurn")):
            turn.echo = True
        elif turn.cut and (words or calls or content.get("modelTurn")):
            # The next message has begun, so the end of the old one never comes.
            turn.cut = turn.tool_turn = turn.handed = False

        for part in (content.get("modelTurn") or {}).get("parts") or []:
            blob = part.get("inlineData") or {}
            if turn.muted:
                break
            if blob.get("mimeType", "").startswith("audio/") and blob.get("data"):
                turn.answered = True
                self._ui.on_voice(base64.b64decode(blob["data"]))
                self._expect_answer()
        if words and not turn.muted:
            turn.answered = True
            turn.reply += words
            self._ui.on_reply(turn.said, False)
            self._expect_answer()
        if calls:
            turn.answered = True
            await self._take_calls(turn, calls)
        elif content.get("turnComplete") and content.get("interactionStatus") != "IN_PROGRESS":
            await self._end_message(turn)

    async def _end_message(self, turn: Turn) -> None:
        if turn.cut:
            turn.cut = turn.tool_turn = turn.handed = turn.answered = False
            return
        if turn.echo:
            turn.muted = turn.echo = turn.tool_turn = turn.handed = turn.answered = False
            return
        if turn.tool_turn:
            turn.tool_turn = turn.handed = turn.answered = False
            return
        if turn.pending:
            return
        if not turn.answered and turn.lost < 2 and (turn.asked or turn.heard.strip()):
            turn.lost += 1
            self._expect_answer()
            frame = await asyncio.to_thread(self._camera.grab)
            if self._turn is turn:
                await self._send_turn(ASK_AGAIN if turn.heard or turn.rounds else turn.asked, frame)
            return
        if not (turn.answered or turn.asked or turn.heard.strip()):
            self._dismiss()  # Only a noise.
            return
        self._finish(turn, turn.said or "Done.")
        await self._renew_if_idle()

    def _finish(self, turn: Turn, reply: str) -> None:
        self._recent.append(((turn.heard or turn.asked).strip()[:300], reply[:300]))
        self._turn = None
        self._cancel_deadline()
        self._last_activity = time.monotonic()
        self._ui.on_reply(reply, True)
        self._show("listening" if self.listening else "idle")

    async def _renew_if_idle(self) -> None:
        """Google ends a connection after some minutes. Move on between two requests."""
        if not self._renew or self._turn:
            return
        self._renew = False
        await self._close()
        if self.listening:
            # Not here: this runs on the reader of the connection that just closed.
            asyncio.ensure_future(self._resume_listening())

    # Steps ------------------------------------------------------------------------------

    async def _take_calls(self, turn: Turn, calls: list[dict[str, Any]]) -> None:
        fresh = [call for call in calls if call.get("id") and call["id"] not in self._seen]
        if not fresh:
            return
        self._seen.update(call["id"] for call in fresh)
        if turn.pending or turn.echo:
            refused = []
            for call in fresh:
                if self._may_join(turn, call):
                    turn.calls.append(call)
                    turn.pending.add(call["id"])
                else:
                    refused.append(call)
            if refused:
                # Decided on an old picture. The result of the running step brings a new one.
                await self._send_results(
                    [(call, "Not done: another step is still running. Wait for its picture.")
                     for call in refused]
                )
            return
        turn.pending = {call["id"] for call in fresh}
        turn.calls = fresh
        turn.open = True
        turn.tool_turn = True
        self._cancel_deadline()
        turn.task = asyncio.create_task(self._work(turn, fresh))

    @staticmethod
    def _may_join(turn: Turn, call: dict[str, Any]) -> bool:
        """Return whether a call can run after those that run now.

        Gemini can send the steps of one message one by one. They then count like steps that
        came together: each still has to find its place unchanged, and the first one that fails
        or changes nothing ends them all. The same step again is a retry, not a second step.
        """
        step = call.get("name"), call.get("args")
        return (
            turn.open
            and turn.tool_turn
            and not turn.echo
            and len(turn.calls) < MAX_CALLS
            and all((other.get("name"), other.get("args")) != step for other in turn.calls)
        )

    @staticmethod
    def _completed(turn: Turn) -> local.Command | None:
        """Return the simple command that the only step of this request has carried out."""
        if turn.rounds or len(turn.calls) != 1 or turn.muted or turn.echo:
            return None
        if turn.heard and time.monotonic() - turn.heard_at < HEARD_SECONDS:
            return None  # "Scroll down" may go on with "to the comments".
        command = local.parse(turn.heard or turn.asked)
        call = turn.calls[0]
        if command and command.is_done_by(str(call.get("name")), call.get("args") or {}):
            return command
        return None

    async def _send_results(self, results: list[tuple[dict[str, Any], str]]) -> None:
        await self._send(
            {
                "toolResponse": {
                    "functionResponses": [
                        {
                            "id": call["id"],
                            "name": call.get("name"),
                            "response": {"output": output},
                            # The picture that follows asks for the next step. An answer to
                            # the bare result would come too early.
                            "scheduling": "SILENT",
                        }
                        for call, output in results
                    ]
                }
            }
        )

    async def _work(self, turn: Turn, calls: list[dict[str, Any]]) -> None:
        try:
            before = await asyncio.to_thread(self._camera.grab)
            view = self._frame or before
            latest = before
            results: list[tuple[dict[str, Any], str]] = []
            refused = ""
            # More calls can join while these run.
            while len(results) < len(calls):
                call = calls[len(results)]
                name, args = str(call.get("name")), dict(call.get("args") or {})
                self._show("working")
                self._ui.on_step(describe(name, args))
                output = await self._actions.run(name, args, view, turn.stop)
                if self._turn is not turn:
                    return
                rest = calls[len(results) + 1:]
                if output.startswith(("Error", "Not done")):
                    # Later calls counted on this one.
                    results.append((call, output))
                    refused = "Not done: an earlier step failed."
                    after = await asyncio.to_thread(self._camera.settled)
                    break
                click = _is_visible_click(name, args)
                if click:
                    after = await asyncio.to_thread(self._camera.after_click, latest)
                elif not rest or any(_is_visible_click(str(later.get("name")),
                                                       later.get("args") or {}) for later in rest):
                    after = await asyncio.to_thread(self._camera.settled)
                else:
                    after = latest
                if self._turn is not turn:
                    return
                if click and after.looks_like(latest) and not check.confirmed(output):
                    again = name == "Click" and self._actions.had_no_effect()
                    results.append((call, f"{output} {NO_CHANGE_YET if again else NO_CHANGE}"))
                    refused = NOT_SENT
                    break
                results.append((call, output))
                latest = after
            if self._turn is not turn:
                return
            turn.open = False
            results += [(later, refused) for later in calls[len(results):]]
            if not refused and (command := self._completed(turn)):
                await self._send_results(results)
                if self._turn is turn:
                    turn.pending = set()
                    self._owed_end = turn.tool_turn
                    self._finish(turn, command.reply())
                    await self._renew_if_idle()
                return
            turn.rounds += 1
            same = [(call.get("name"), call.get("args")) for call in calls]
            # A covered window changes without a change in the picture.
            hidden = all(str(name).startswith("Background") for name, _ in same)
            stuck = same == turn.last_calls and after.looks_like(before) and not hidden
            turn.idle_repeats = turn.idle_repeats + 1 if stuck else 0
            turn.last_calls = same
            await self._send_results(results)
            if turn.rounds >= MAX_ROUNDS or turn.idle_repeats >= 3:
                turn.pending = set()
                self._handle = None  # Its last message would still wait for a next step.
                self._finish(turn, "Paused, this is taking long. Look at the screen and say go on.")
                await self._close()
                if self.listening:
                    await self._resume_listening()
                return
            text = NEXT_STEP
            if turn.idle_repeats:
                text = SAME_AGAIN + " " + text
            turn.pending = set()
            turn.answered = False
            turn.lost = 0
            turn.reply = ""
            turn.handed = turn.tool_turn or turn.muted
            turn.muted = turn.echo
            self._show("thinking")
            self._expect_answer()
            close = refused or turn.idle_repeats or any(name in _CLOSE_LOOKS for name, _ in same)
            await self._send_turn(text, after, HIGH if close else MEDIUM, repeat=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("A step broke")
            if self._turn is turn:
                await self._fail("Something went wrong with that step. Ask again.")
