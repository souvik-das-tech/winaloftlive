"""Decides what the user has to allow first, before a tool runs."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from winaloftlive.desktop import approval
from winaloftlive.infrastructure.thread_affinity import run_uia_affine

logger = logging.getLogger(__name__)

# These only look, or, like Workflow, act through steps that are judged themselves.
_FREE = frozenset(
    {"Snapshot", "ShowNumbers", "Wait", "WaitFor", "Scrape", "Notification", "Workflow", "Mark"}
)
_READING_MODES = frozenset({"read", "list", "search", "info", "get"})
_MAX_LISTED = 5
#: Whatever the model calls these, they can't pay, send, delete or run anything.
_HARMLESS = (_FREE - {"Workflow"}) | {"CopyScreen", "Scroll", "Clipboard"}
_RANK = {approval.SEND: 1, approval.COMMAND: 2, approval.DELETE: 3, approval.PAY: 4}


def is_harmless(name: str, args: dict[str, Any]) -> bool:
    """Return whether a call only looks, so that what the model says about it doesn't matter."""
    mode = args.get("mode")
    if name in _HARMLESS or mode in _READING_MODES:
        return True
    if name in ("Click", "BackgroundClick"):
        return args.get("clicks", 1) == 0
    if name == "Move":
        return args.get("drag") in (None, False, "false")
    if name == "PowerShell":
        return not args.get("command") and not args.get("kill")
    if name == "Workflow":
        return mode != "run"
    return name == "App" and mode == "switch"


def take_risk(name: str, args: dict[str, Any]) -> str:
    """Take what the model calls this step out of its arguments.

    Raises:
        ValueError: It did not say, so the step must not run.
    """
    risk = args.pop("risk", None)
    if is_harmless(name, args):
        return approval.SAFE
    if risk not in approval.RISKS:
        raise ValueError(
            f"Nothing was done. Say what this step does with risk: {', '.join(approval.RISKS)}."
        )
    return risk


@dataclass(frozen=True)
class Question:
    """Something the user has to allow first."""

    title: str
    detail: str = ""
    effect: str = ""
    # Not compared: a title such as "(3) Inbox" can change while the user is reading.
    where: str = field(default="", compare=False)
    #: The control that would be pressed. It must still be there after the answer.
    target: str = ""
    #: Whether saying "Allow" is enough. Paying, deleting and running something need a click.
    voice: bool = False

    def text(self) -> str:
        """Return everything below the title."""
        where = f"In: {self.where}" if self.where else ""
        effect = approval.EFFECTS.get(self.effect, "")
        return "\n\n".join(part for part in (where, effect, approval.visible(self.detail)) if part)


def question_for(name: str, args: dict[str, Any]) -> Question | None:
    """Return what to ask before a call that can lose data or run code, or None."""
    mode = args.get("mode")
    if name == "PowerShell" and args.get("command"):
        return Question("Run this command?", str(args["command"]))
    if name == "PowerShell" and args.get("kill"):
        return Question("End this background job?", str(args.get("job_id")))
    if name == "FileSystem":
        path = str(args.get("path"))
        if mode in ("delete", "recycle"):
            title = "Delete this for good?" if mode == "delete" else "Move this to the Recycle Bin?"
            return Question(title, path)
        if mode == "move":
            return Question("Move this?", f"{path}\nto {args.get('destination')}", voice=True)
        if mode == "copy" and args.get("overwrite"):
            return Question("Replace what is there?", str(args.get("destination")))
        if mode == "write" and not args.get("append"):
            return Question("Write this file?", f"{path}\n\n{args.get('content') or ''}")
    if name == "Registry" and mode in ("set", "delete"):
        title = "Change the registry?" if mode == "set" else "Delete from the registry?"
        value = f" = {args.get('value')}" if mode == "set" else ""
        return Question(title, f"{args.get('path')}\n{args.get('name') or ''}{value}")
    if name == "Process" and mode == "kill":
        return Question("End this program?", str(args.get("name") or args.get("pid")))
    if name == "App" and mode == "launch_executable":
        arguments = args.get("args") or []
        if isinstance(arguments, list):
            arguments = " ".join(map(str, arguments))
        return Question("Run this program?", f"{args.get('executable')} {arguments}".strip())
    if name == "Workflow" and mode == "delete":
        return Question("Delete this workflow?", str(args.get("name")))
    if name == "Workflow" and mode == "save" and args.get("overwrite"):
        return Question("Replace this workflow?", str(args.get("name")))
    return None


class Gate:
    """Looks at what a call is about to do on the screen."""

    def __init__(self, desktop: Any, mode: Callable[[], str]) -> None:
        self._desktop = desktop
        self._mode = mode

    @property
    def off(self) -> bool:
        """Whether the user does not want to be asked at all."""
        return self._mode() == approval.NEVER

    async def question(
        self, name: str, args: dict[str, Any], risk: str = approval.SAFE
    ) -> Question | None:
        """Return what the user has to be asked before this call, or None.

        Args:
            name: The tool.
            args: Its arguments.
            risk: What the model says that this step does. It can add a question or make one
                stricter, but "safe" never takes one away.
        """
        if self.off:
            return None
        question = question_for(name, args)
        if question is None and name not in _FREE:
            try:
                question = await self._risk(name, args)
            except Exception as error:
                # The tool reports wrong arguments and vanished windows better than the gate.
                logger.info("The target of %s could not be read: %s", name, type(error).__name__)
        if risk != approval.SAFE:
            question = await self._declared(name, args, risk, question)
        if question or self._mode() != approval.ALWAYS:
            return question
        if name in _FREE or args.get("mode") in _READING_MODES:
            return None
        return Question(f"Use {name}?", json.dumps(args, ensure_ascii=False, indent=1, default=str), voice=True)

    async def _declared(
        self, name: str, args: dict[str, Any], risk: str, question: Question | None
    ) -> Question:
        """Return the question for a step that the model itself calls risky."""
        voice = risk == approval.SEND
        if question:
            if risk != approval.COMMAND and _RANK[risk] > _RANK.get(question.effect, 0):
                question = replace(question, effect=risk)
            return replace(question, voice=question.voice and voice)
        target = {"name": "", "title": "", "process": ""}
        if name in _AIMED:
            try:
                target = await self._target(name, args)
            except Exception as error:
                logger.info("The target of %s has no name: %s", name, type(error).__name__)
        title, detail = _words(name, args, " ".join(target["name"].split()))
        where = target["title"] or target["process"]
        return Question(title, detail, risk, where, target["name"], voice)

    async def _risk(self, name: str, args: dict[str, Any]) -> Question | None:
        if name in ("Click", "BackgroundClick"):
            if args.get("button", "left") != "left" or args.get("clicks", 1) == 0:
                return None
            return self._press(await self._target(name, args))
        if name == "MultiSelect":
            targets = [
                await self._target(name, {"loc": self._desktop.get_coordinates_from_label(label)})
                for label in args.get("labels") or []
            ]
            risky = [question for question in map(self._press, targets) if question]
            if not risky:
                return None
            names = "\n".join(question.target for question in risky[:_MAX_LISTED])
            voice = all(question.voice for question in risky)
            return Question(
                "Press several things?", names, risky[0].effect, risky[0].where, voice=voice
            )
        if name in ("Type", "BackgroundType"):
            text = str(args.get("text") or "")
            if "\n" not in text and not args.get("press_enter"):
                return None
            target = await self._target(name, args)
            if _is_address_bar(target["name"]):
                return None
            if not approval.is_chat(target["process"], target["title"]):
                return None
            return Question(
                "Type this and press Enter?", text, approval.SEND, target["title"], voice=True
            )
        if name == "Shortcut":
            keys = str(args.get("shortcut") or "")
            target = await self._target(name, {})
            effect = approval.effect_of_keys(keys, target["process"], target["title"])
            if effect is None or (effect == approval.SEND and _is_address_bar(target["name"])):
                return None
            where = target["title"] or target["process"]
            return Question(f"Press {keys}?", "", effect, where, voice=effect == approval.SEND)
        return None

    async def _target(self, name: str, args: dict[str, Any]) -> dict[str, str]:
        background = name.startswith("Background")
        loc = args.get("loc")

        def look() -> dict[str, str]:
            return self._desktop.describe_target(
                label=args.get("label"),
                loc=None if loc is None else (int(loc[0]), int(loc[1])),
                name=args.get("name"),
                window_name=args.get("window_name"),
                background=background,
            )

        return await (asyncio.to_thread(look) if background else run_uia_affine(look))

    def _press(self, target: dict[str, str]) -> Question | None:
        effect = approval.effect_of_press(target["name"], target["control_type"])
        if effect is None:
            return None
        shown = " ".join(target["name"].split())
        where = target["title"] or target["process"]
        voice = effect == approval.SEND
        return Question(f"Press “{shown}”?", "", effect, where, target["name"], voice)


_AIMED = frozenset({"Click", "BackgroundClick", "Type", "BackgroundType", "Shortcut"})


def _words(name: str, args: dict[str, Any], target: str) -> tuple[str, str]:
    """Return the title and the details of a question about a step."""
    if name in ("Click", "BackgroundClick"):
        if target:
            return f"Press “{target}”?", ""
        place = args.get("loc") or args.get("name") or args.get("label")
        return "Click here?", f"The control does not say what it is. Place: {place}"
    if name in ("Type", "BackgroundType"):
        enter = " and press Enter" if args.get("press_enter") else ""
        return f"Type this{enter}?", str(args.get("text") or "")
    if name == "Shortcut":
        return f"Press {args.get('shortcut')}?", ""
    if name == "App":
        return f"Open {args.get('name')}?", ""
    if name == "Workflow":
        return f"Run “{args.get('name')}”?", str(args.get("inputs") or "")
    return f"Use {name}?", json.dumps(args, ensure_ascii=False, indent=1, default=str)


def _is_address_bar(name: str) -> bool:
    """Enter opens a page there, also while the page in front is a chat."""
    name = name.casefold()
    return "address and search bar" in name or "or enter address" in name
