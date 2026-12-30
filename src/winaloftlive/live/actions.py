"""What Gemini may do: the desktop tools in the shape that the live model handles best.

Gemini points at a 0-1000 grid over the picture, while the tools take screen pixels. Models also
mix up [x, y] and [y, x] lists. So the model gets plain ``x`` and ``y``, converted here.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

import win32api
import win32gui

from winaloftlive.desktop import approval, pointer_overlay
from winaloftlive.desktop.background_press import NotAsked, PressError, names_agree, pressable_at
from winaloftlive.desktop.control import current_stop, only_front
from winaloftlive.infrastructure.thread_affinity import run_uia_affine
from winaloftlive.live import check, local
from winaloftlive.live.gate import Gate, Question, take_risk
from winaloftlive.live.screen import Frame
from winaloftlive.toolkit import NotAllowed, Toolbox
from winaloftlive.workflow.recorder import recorder

logger = logging.getLogger(__name__)

MAX_OUTPUT = 16_000

_X = "Horizontal position in the latest screen picture: 0 is the left edge, 1000 the right."
_Y = "Vertical position in the latest screen picture: 0 is the top edge, 1000 the bottom."
_RISK = (
    "What this step does when it runs. pay: spends money or places an order. send: sends, posts, "
    "shares or submits something to others. delete: deletes or overwrites something. command: "
    "runs a command, script or unknown program. safe: none of these, such as opening, looking, "
    "moving around or filling in a box."
)
_LABEL = "Number of a control from the last Snapshot, instead of x and y."


@dataclass(frozen=True)
class Shape:
    """How one tool differs from its Python signature when Gemini sees it."""

    description: str | None = None
    hide: frozenset[str] = frozenset()
    #: Tool argument -> names of the x and y that replace it.
    points: dict[str, tuple[str, str]] = field(default_factory=dict)
    enums: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: The tool gets the bounds of the display in the picture as ``display``.
    display: bool = False


_AT = {"loc": ("x", "y")}
SHAPES: dict[str, Shape] = {
    "App": Shape(
        "Open or switch to an app. mode=launch starts an app by its Start menu name, "
        "mode=switch brings an open window to the front, mode=launch_executable runs a program "
        "by full path.",
        hide=frozenset({"window_loc", "window_size"}),
        enums={"mode": ("launch", "switch", "launch_executable")},
    ),
    "Snapshot": Shape(),
    "Click": Shape(
        "Click at x, y or on a label. Leaves the owner's mouse alone where the app allows it. clicks=2 opens files, folders and desktop icons; clicks=0 "
        "only hovers.",
        points=_AT,
    ),
    "Type": Shape(
        "Type text. With x, y or label it clicks that field first; without, the text goes where "
        "the keyboard focus is. clear=true empties the field first, press_enter=true submits.",
        points=_AT,
    ),
    "BackgroundClick": Shape(
        "Press a button, link, checkbox, tab, menu or list item without the owner's mouse and "
        "keyboard, also in a covered window. The owner sees a blue pointer there. Give one of: "
        "x and y; label; or name, the control's exact text. window_name picks the window for a "
        "position or a name. One left click only: use Click for a double or right click, and "
        "where this one says it can't.",
        points=_AT,
    ),
    "BackgroundType": Shape(
        "Put text into a text box without the owner's mouse and keyboard, also in a covered "
        "window. Give one of: x and y; label; or name, the box's exact name. window_name picks "
        "the window for a position or a name. The text goes at the end; clear=true replaces what "
        "is there, press_enter=true submits. The result says what the box holds afterwards. Use "
        "Type where this one says it can't.",
        points=_AT,
    ),
    "ShowNumbers": Shape(),
    "Mark": Shape(
        "Show the owner something on their screen, when they ask where something is or how to do "
        "it themselves. Nothing is clicked. kind=label puts a few words with an arrow at x, y; "
        "kind=box frames an area from corner x, y to corner x2, y2; kind=line underlines from "
        "x, y to x2, y2. Instead of positions, label takes a control of the last Snapshot, "
        "which is more exact. Write text in the owner's language. Several marks can be up.",
        points={"loc": ("x", "y"), "to": ("x2", "y2")},
    ),
    "CopyScreen": Shape(
        "Copy a part of the screen as a picture to the clipboard: from corner x, y to corner "
        "x2, y2, or whole_screen=true. The bar is never in it.",
        points={"loc": ("x", "y"), "to": ("x2", "y2")},
        hide=frozenset({"display"}),
        display=True,
    ),
    "Scroll": Shape("Scroll at x, y. Always give the position. wheel_times=5 is about half a page.", points=_AT),
    "Move": Shape(
        "Move the pointer to x, y. drag=true drags there, from from_x, from_y if given.",
        points={"loc": ("x", "y"), "from_loc": ("from_x", "from_y")},
    ),
    "Shortcut": Shape("Press a key or key combination such as enter, ctrl+c, alt+tab or win+r."),
    "MultiSelect": Shape("Select several items by their Snapshot labels.", hide=frozenset({"locs"})),
    "WaitFor": Shape(),
    "Wait": Shape(),
    "Clipboard": Shape(),
    "PowerShell": Shape(),
    "FileSystem": Shape(),
    "Process": Shape(),
    "Registry": Shape(),
    "Scrape": Shape(),
    "Workflow": Shape(),
    "Notification": Shape(hide=frozenset({"app_id"})),
}
_POINTER_TOOLS = frozenset({"Click", "Type", "Scroll", "Move", "MultiSelect"})
_BACKGROUND_TOOLS = frozenset({"BackgroundClick", "BackgroundType"})
_INPUT_TOOLS = _POINTER_TOOLS | _BACKGROUND_TOOLS | {
    "Shortcut", "Snapshot", "ShowNumbers", "WaitFor",
}  # fmt: skip


def _simplify(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop the looser alternatives that the tools accept but the model should not use."""
    options = [item for item in schema.pop("anyOf", []) if item.get("type") != "null"]
    if len(options) > 1:
        options = [item for item in options if item.get("type") != "string"] or options
    if options:
        numbers = [item for item in options if item.get("type") in ("integer", "number")]
        schema.update(numbers[-1] if len(numbers) == len(options) else options[0])
    schema.pop("title", None)
    if schema.get("default", ...) is None:
        del schema["default"]
    return schema


def declarations(toolbox: Toolbox) -> list[dict[str, Any]]:
    """Return the function declarations for the live session."""
    result = []
    for name, shape in SHAPES.items():
        tool = toolbox.tools[name]
        schema = deepcopy(tool.schema())
        properties: dict[str, Any] = {}
        for argument, spec in schema.get("properties", {}).items():
            if argument in shape.hide:
                continue
            if argument in shape.points:
                x, y = shape.points[argument]
                properties[x] = {"type": "integer", "description": _X}
                properties[y] = {"type": "integer", "description": _Y}
                continue
            spec = _simplify(spec)
            if argument in shape.enums:
                spec["enum"] = list(shape.enums[argument])
            if argument == "label":
                spec["description"] = _LABEL
            properties[argument] = spec
        properties["risk"] = {
            "type": "string", "enum": list(approval.RISKS), "description": _RISK,
        }  # fmt: skip
        parameters: dict[str, Any] = {"type": "object", "properties": properties}
        required = [item for item in schema.get("required", []) if item in properties]
        parameters["required"] = [*required, "risk"]
        result.append(
            {
                "name": name,
                "description": shape.description or tool.description,
                "parametersJsonSchema": parameters,
                "behavior": "NON_BLOCKING",
            }
        )
    return result


_WORKFLOW_WORDS = {
    "list": ("Looking at your workflows", ""),
    "record_start": ("Getting ready to watch", ""),
    "record_stop": ("Reading what you showed", ""),
}


def describe(name: str, args: dict[str, Any]) -> str:
    """Return a few words on what is happening, for the bar."""
    first = {
        "App": ("Opening", args.get("name") or os.path.basename(str(args.get("executable") or ""))),
        "Type": ("Typing", args.get("text")),
        "BackgroundType": ("Typing", args.get("text")),
        "Workflow": _WORKFLOW_WORDS.get(str(args.get("mode")), ("Workflow", args.get("name"))),
        "Shortcut": ("Pressing", args.get("shortcut")),
        "Scroll": ("Scrolling", args.get("direction") or "down"),
        "Scrape": ("Reading", args.get("url")),
        "FileSystem": ("Files:", args.get("mode")),
        "Clipboard": ("Clipboard:", args.get("mode")),
        "Process": ("Programs:", args.get("mode")),
        "Registry": ("Registry:", args.get("mode")),
    }
    fixed = {
        "Click": "Clicking",
        "BackgroundClick": "Clicking",
        "ShowNumbers": "Showing numbers",
        "Mark": "Showing you",
        "CopyScreen": "Copying the screen",
        "Move": "Moving the pointer",
        "Snapshot": "Reading the window",
        "MultiSelect": "Selecting",
        "PowerShell": "Running a command",
        "Notification": "Showing a notification",
        "Wait": "Waiting",
        "WaitFor": "Waiting",
    }
    if name in fixed:
        return fixed[name]
    verb, what = first.get(name, (name, ""))
    text = " ".join(f"{verb} {what or ''}".split())
    return text if len(text) <= 60 else text[:59] + "…"


#: They change nothing, so the same button after them is still the same press.
_LOOKING_TOOLS = frozenset(
    {"Snapshot", "ShowNumbers", "Wait", "WaitFor", "Scrape", "Mark", "CopyScreen", "Notification"}
)


#: A click at a place that has changed would hit something that Gemini has not seen.
_AIMED_TOOLS = _BACKGROUND_TOOLS | {"Click", "Type", "Scroll", "Move"}
#: A second try this close to the first one, in pixels, is the same place.
_SAME_PLACE = 40
#: A press that changed nothing is remembered this long, also after the owner says "go on".
_MOUSE_SECONDS = 120.0
_NOT_LAUNCHED = ("not found in start menu", "failed to launch", "invalid app identifier")
_TABBED = frozenset({"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "explorer"})


def _near(a: Any, b: Any) -> bool:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= _SAME_PLACE


class Actions:
    """Runs the calls that Gemini makes."""

    def __init__(
        self,
        toolbox: Toolbox,
        desktop: Any,
        *,
        ask: Callable[[Question], Awaitable[str]],
        ask_before: Callable[[], str],
        before_input: Callable[[], None] = lambda: None,
        clear_way: Callable[[list[list[int]]], AbstractContextManager[Any]] = lambda _: nullcontext(),
        grab: Callable[[], Frame] | None = None,
        one_window: Callable[[], bool] = lambda: False,
        slow: Callable[[], bool] = lambda: False,
    ) -> None:
        """Bind the tools to the screen and the person in front of it.

        Args:
            toolbox: The tools.
            desktop: The desktop that knows where the labels of the last Snapshot are.
            ask: Shows a question and waits. Returns allow, deny or timeout.
            ask_before: When to ask: risky, always or never.
            before_input: Gives the keyboard focus back to the user's window.
            clear_way: Lets clicks at these points pass through the bar.
            grab: Takes a picture, to check a place right before a click.
            one_window: Whether only the window in front may be read.
            slow: Whether the user wants to follow the pointer.
        """
        self.toolbox = toolbox
        self.desktop = desktop
        self._ask = ask
        self._gate = Gate(desktop, ask_before)
        self._one_window = one_window
        self._slow = slow
        self._before_input = before_input
        self._clear_way = clear_way
        self._grab = grab
        #: Request and place of the last click that was refused because the place had changed.
        self._refused: tuple[object, Any] | None = None
        #: Request and place of the last click.
        self._clicked: tuple[object, Any] | None = None
        #: Window and place of the last click that was done without the mouse.
        self._pressed: tuple[int, Any] | None = None
        #: Window, place and time of a press that the app accepted but that changed nothing.
        self._no_effect: tuple[int, Any, float] | None = None
        #: Nothing was done since the last Snapshot, so its labels are where they were.
        self._fresh_labels = False
        #: What was sent last, and for which request, until something else happens.
        self._sent: tuple[object, Question] | None = None
        toolbox.host = self

    def prepare(self, name: str, args: dict[str, Any], frame: Frame) -> dict[str, Any]:
        """Turn the model's arguments into those of the tool.

        Raises:
            ValueError: Something is missing, unknown or off the screen.
        """
        shape = SHAPES.get(name)
        if shape is None:
            raise ValueError(f"There is no tool {name}.")
        args = {key: value for key, value in args.items() if value is not None}
        for hidden in shape.hide | shape.points.keys():
            if hidden in args:
                raise ValueError(f"{name} has no argument {hidden}.")
        for argument, (x, y) in shape.points.items():
            if (x in args) != (y in args):
                raise ValueError(f"Give both {x} and {y}.")
            if x in args:
                args[argument] = frame.to_pixels(float(args.pop(x)), float(args.pop(y)))
        # The background tools need the window and the name behind a label too.
        if name not in _BACKGROUND_TOOLS | {"Mark"} and "loc" in shape.points and "label" in args:
            label = int(args.pop("label"))
            if self.desktop.desktop_state is None:
                raise ValueError("There are no labels yet. Call Snapshot first.")
            args["loc"] = list(self.desktop.get_coordinates_from_label(label))
        if shape.display:
            args["display"] = list(frame.rect)
        return args

    async def run(
        self, name: str, args: dict[str, Any], frame: Frame, stop: threading.Event
    ) -> str:
        """Run one call and return what to tell the model. Never raises for a failed tool."""
        current_stop.set(stop)
        args = dict(args)
        try:
            risk = take_risk(name, args)
            label = args.get("label")
            ready = self.prepare(name, args, frame)

            async def still_there() -> None:
                await self._check_target(name, ready, label, frame)

            await still_there()
            text = await self.step(name, ready, risk, still_there)
        except NotAllowed as error:
            return f"Not done: {error}"
        except Exception as error:
            logger.warning("%s failed: %s: %.200s", name, type(error).__name__, error)
            return f"Error: {error}"
        logger.info("%s ran", name)
        return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n[Cut here.]"

    def had_no_effect(self) -> bool:
        """Note that nothing visible changed after the last step.

        Some apps accept a press in the background and do nothing. The next click at that place
        then uses the real mouse, instead of asking the app in vain again.

        Returns:
            Whether that is so for the last step.
        """
        if self._pressed is None:
            return False
        self._no_effect = *self._pressed, time.monotonic()
        logger.info("Nothing changed after a click without the mouse")
        return True

    def _needs_mouse(self, name: str, args: dict[str, Any]) -> bool:
        """Return whether this click was tried here without the mouse, to no effect."""
        if self._no_effect is None or name != "Click" or args.get("loc") is None:
            return False
        window, point, when = self._no_effect
        return (
            time.monotonic() - when < _MOUSE_SECONDS
            and _near(point, args["loc"])
            and pointer_overlay.root_window_at(*map(int, args["loc"])) == window
        )

    async def quick(self, command: local.Command, stop: threading.Event) -> str | None:
        """Do a command that needs no AI, and return what to tell the user.

        Returns:
            None if it can't be done this way. Nothing was done then.
        """
        current_stop.set(stop)
        self._before_input()
        if recorder.running():
            return None
        window = win32gui.GetForegroundWindow()
        if command.kind == local.SCROLL:
            left, top, right, bottom = win32gui.GetWindowRect(window)
            middle = (left + right) // 2, (top + bottom) // 2
            if pointer_overlay.root_window_at(*middle) != window:
                return None
            name, args = "Scroll", {
                "loc": list(middle), "direction": command.what, "wheel_times": command.amount,
            }  # fmt: skip
        elif command.kind == local.TAB:
            if self.desktop.process_of(window) not in _TABBED:
                return None
            name, args = "Shortcut", {"shortcut": "ctrl+t"}
        elif command.kind == local.KEY:
            name, args = "Shortcut", {"shortcut": command.what}
        else:
            name, args = "App", {"mode": "launch", "name": command.what}
        try:
            output = await self.step(name, args)
        except NotAllowed:
            return "Okay, not done."
        except Exception as error:
            logger.warning("A quick %s failed: %s", name, type(error).__name__)
            # Something may have happened already, so nobody tries it again by itself.
            return None if name == "App" else "That did not work. Ask again."
        if name == "App":
            if any(part in output.casefold() for part in _NOT_LAUNCHED):
                return None
            if "not detected yet" in output or "not in the foreground" in output:
                return f"Opening {command.what}."
        if "already" in output:
            return f"It is at the {'end' if command.what == 'down' else 'start'} already."
        return command.reply()

    async def _check_target(
        self, name: str, args: dict[str, Any], label: Any, frame: Frame
    ) -> None:
        """Compare the place of a click with the picture that Gemini decided on.

        Raises:
            NotAllowed: Something else is there now.
        """
        if name == "MultiSelect":
            for item in args.get("labels") or []:
                place = list(self.desktop.get_coordinates_from_label(int(item)))
                await self._check_target("Click", {"loc": place}, item, frame)
            return
        drag = args.get("drag") not in (None, False, "false")
        point = args.get("from_loc") if drag and "from_loc" in args else args.get("loc")
        if point is None or name not in _AIMED_TOOLS or args.get("window_name"):
            return
        if args.get("clicks", 1) == 0 or (name == "Move" and not drag):
            return
        x, y = int(point[0]), int(point[1])
        if label is not None and not self._fresh_labels:
            await self._check_label(int(label), x, y)
        if self._grab is None:
            return
        now = await asyncio.to_thread(self._grab)
        if not check.same_window(frame, now, x, y):
            raise NotAllowed(
                "Another window is at that place now, so nothing was done. Look at the new picture."
            )
        request = current_stop.get()
        # What scrolls has moved anyway, and a box that was just clicked shows its cursor.
        if name == "Scroll" or (
            name == "Type" and self._clicked and self._clicked[0] is request
            and _near(self._clicked[1], point)
        ):  # fmt: skip
            return
        if check.same_place(frame, now, x, y):
            return
        if self._refused and self._refused[0] is request and _near(self._refused[1], point):
            self._refused = None  # A video or an animation: it never looks the same.
            return
        self._refused = request, point
        raise NotAllowed(
            "That place has changed since your picture, so nothing was done. Look at the new "
            "picture. If the target is still there, do it again."
        )

    async def _check_label(self, label: int, x: int, y: int) -> None:
        tree = getattr(self.desktop.desktop_state, "tree_state", None)
        if tree is None:
            return
        wanted = tree.interactive_nodes[label].name
        found, _ = await run_uia_affine(pressable_at, x, y)
        if not names_agree(wanted, found):
            raise NotAllowed(
                f"'{found}' is at the place of label {label} now, not '{wanted}', so nothing was "
                "done. Take a new Snapshot."
            )

    async def step(
        self,
        name: str,
        args: dict[str, Any],
        risk: str = approval.SAFE,
        still_there: Callable[[], Awaitable[None]] | None = None,
    ) -> str:
        """Run one tool with its own arguments, and ask the user first where needed.

        Args:
            name: The tool.
            args: Its arguments.
            risk: What the model says that this step does.
            still_there: Raises NotAllowed if the target changed while the user was asked.

        Raises:
            NotAllowed: The user did not say yes.
            Exception: The tool failed.
        """
        if name != "Workflow" and recorder.running():
            raise NotAllowed(
                "The owner is showing you steps right now. When they are finished, call Workflow "
                "with mode=record_stop first."
            )
        points = [args[key] for key in ("loc", "from_loc") if key in args]
        if name not in _POINTER_TOOLS | _BACKGROUND_TOOLS:
            points = []
        if self._one_window() and args.get("window_name"):
            raise NotAllowed(
                "The owner lets you see and use the window in front only. Leave out window_name."
            )
        question = await self._look(name, args, points, risk)
        if question and self._sent and self._sent[0] is current_stop.get():
            if self._sent[1] == question:
                raise NotAllowed(
                    "You pressed this for the same request already, and it worked even if nothing "
                    "changed on the screen. A second time could send twice. Tell the owner it is done."
                )
        if question:
            await self.confirm(question)
            # The screen can change while the user is reading.
            if await self._look(name, args, points, risk) != question:
                raise NotAllowed(
                    "The screen changed while the owner was asked. Look at it again first."
                )
            if still_there:
                await still_there()
        if name in _POINTER_TOOLS | _BACKGROUND_TOOLS | {"Shortcut", "App"}:
            pointer_overlay.clear_marks()  # What they point at is about to change.
        approved = approval.approved_target.set(question.target if question else None)
        gated = approval.gated.set(not self._gate.off)
        front = only_front.set(self._one_window())
        slow = pointer_overlay.slow_pointer.set(self._slow())
        try:
            with self._clear_way(points):
                output = await self._act(name, args, risk)
        finally:
            pointer_overlay.slow_pointer.reset(slow)
            only_front.reset(front)
            approval.gated.reset(gated)
            approval.approved_target.reset(approved)
        if question and question.effect in (approval.SEND, approval.PAY):
            self._sent = current_stop.get(), question
        elif name not in _LOOKING_TOOLS:
            self._sent = None
        if name in ("Snapshot", "ShowNumbers"):
            self._fresh_labels = True
        elif name not in _LOOKING_TOOLS:
            self._fresh_labels = False
            self._clicked = (
                (current_stop.get(), args["loc"]) if name == "Click" and "loc" in args else None
            )
        return output if isinstance(output, str) else repr(output)

    async def _act(self, name: str, args: dict[str, Any], risk: str) -> Any:
        """Run the tool, with the app's own pointer where that works, else with the mouse."""
        if name not in _LOOKING_TOOLS:
            self._pressed = None
        work = self._without_mouse(name, args)
        if work and self._needs_mouse(name, args):
            # The app names what is there more exactly than the gate, which asked nothing so far.
            if approval.approved_target.get() is None and await self._gate.question(
                "BackgroundClick", {"loc": args["loc"]}, risk
            ):
                return await self.step("BackgroundClick", {"loc": args["loc"]}, risk)
            logger.info("Click uses the mouse: without it, nothing changed")
            work = None
        if work:
            window = pointer_overlay.root_window_at(*map(int, args["loc"]))
            try:
                output = await asyncio.to_thread(work)
                if name == "Click":
                    self._pressed = window, args["loc"]
                return output
            except NotAsked:
                return await self.step("BackgroundClick", {"loc": args["loc"]}, risk)
            except (PressError, ValueError) as error:
                if getattr(error, "touched", False):
                    raise
                logger.info("%s needs the mouse: %.120s", name, error)
        tool = self.toolbox.tools[name]
        if name not in _POINTER_TOOLS - {"Move"} or args.get("clicks") == 0:
            return await tool.call(args)
        before = win32api.GetCursorPos()
        if self._slow() and args.get("loc"):
            await asyncio.sleep(pointer_overlay.point_at(*args["loc"]))
        try:
            return await tool.call(args)
        finally:
            await self._return_mouse(before, args.get("loc"))

    def _without_mouse(self, name: str, args: dict[str, Any]) -> Callable[[], str] | None:
        """Return how to do this call without the mouse, if there may be a way."""
        loc = args.get("loc")
        if loc is None:
            return None
        point = int(loc[0]), int(loc[1])
        if name == "Click" and args.get("button", "left") == "left":
            clicks = args.get("clicks", 1)
            if clicks in (1, 2):
                return lambda: self.desktop.quiet_click(point, double=clicks == 2)
        if name == "Type" and args.get("caret_position", "idle") != "start":
            clear, enter = args.get("clear", False), args.get("press_enter", False)
            if isinstance(clear, bool) and isinstance(enter, bool):
                text = str(args.get("text") or "")
                return lambda: self.desktop.quiet_type(point, text, clear, enter)
        if name == "Scroll":
            direction, times = args.get("direction", "down"), args.get("wheel_times", 1)
            across = args.get("type", "vertical") == "horizontal"
            ways = {"left": -1, "right": 1} if across else {"up": -1, "down": 1}
            if direction in ways and isinstance(times, int) and times > 0:
                return lambda: self.desktop.quiet_scroll(point, across, ways[direction] * times)
        return None

    @staticmethod
    async def _return_mouse(before: tuple[int, int], loc: list[int] | None) -> None:
        """Put the pointer back, unless the user has moved it meanwhile."""
        await asyncio.sleep(0.05)  # The app reads the place of a wheel step a moment later.
        try:
            now = win32api.GetCursorPos()
            if loc and max(abs(now[0] - loc[0]), abs(now[1] - loc[1])) <= 2:
                win32api.SetCursorPos(before)
        except Exception:
            logger.debug("The pointer could not be put back", exc_info=True)

    async def _look(
        self, name: str, args: dict[str, Any], points: list[list[int]], risk: str
    ) -> Question | None:
        """Return what to ask before this call, with the user's own window in front."""
        if name in _INPUT_TOOLS:
            self._before_input()
        with self._clear_way(points):
            return await self._gate.question(name, args, risk)

    async def confirm(self, question: Question) -> None:
        """Ask the user.

        Raises:
            NotAllowed: The answer was no, or there was none.
        """
        answer = await self._ask(question)
        if answer == "timeout":
            raise NotAllowed("The owner did not answer in time. Tell them, and ask what they want.")
        if answer != "allow":
            raise NotAllowed(
                "The owner did not allow it. Do not try it another way. "
                "Ask what they want instead."
            )
