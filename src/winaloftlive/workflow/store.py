"""Workflows on disk: one readable JSON file each, with {{inputs}} instead of private text."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FOLDER = Path.home() / ".winaloftlive" / "workflows"
MAX_STEPS = 40
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_INPUT = re.compile(r"\{\{\s*(\w{1,40})\s*\}\}")
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)")
# Steps find their target by name, so they still work when a window has moved.
STEP_ARGUMENTS: dict[str, tuple[set[str], set[str]]] = {
    "App": ({"mode", "name"}, set()),
    "BackgroundClick": ({"name", "window_name"}, set()),
    "BackgroundType": (
        {"name", "window_name", "text"},
        {"clear", "press_enter", "brief_focus"},
    ),
    "Shortcut": ({"shortcut"}, set()),
    "Wait": ({"duration"}, set()),
    "WaitFor": ({"condition"}, {"text", "window_name", "timeout", "use_dom"}),
}


class WorkflowError(ValueError):
    """The workflow or its name can't be used, with the reason."""


def slug(name: str) -> str:
    """Return the name in the form it is saved under.

    Raises:
        WorkflowError: If letters, numbers and hyphens are not enough to write it.
    """
    value = re.sub(r"[\s_]+", "-", name.strip().casefold())
    if not _NAME.fullmatch(value) or _RESERVED.fullmatch(value):
        raise WorkflowError(
            "A workflow name has up to 48 letters a-z, numbers and hyphens, such as send-report."
        )
    return value


def check_steps(steps: Any) -> list[dict[str, Any]]:
    """Return the steps, checked.

    Raises:
        WorkflowError: Naming the first step that is wrong.
    """
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except ValueError as error:
            raise WorkflowError(f"steps is not valid JSON: {error}") from None
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise WorkflowError(f"steps must be a list of 1 to {MAX_STEPS} steps.")
    checked = []
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or set(step) != {"tool", "args"}:
            raise WorkflowError(f'Step {number} must look like {{"tool": ..., "args": {{...}}}}.')
        tool, args = step["tool"], step["args"]
        if tool not in STEP_ARGUMENTS:
            raise WorkflowError(
                f"Step {number}: {tool} can't be a step. Use {', '.join(STEP_ARGUMENTS)}."
            )
        needed, optional = STEP_ARGUMENTS[tool]
        if not isinstance(args, dict) or needed - set(args) or set(args) - needed - optional:
            extra = f" and may have {', '.join(sorted(optional))}" if optional else ""
            raise WorkflowError(
                f"Step {number}: {tool} needs {', '.join(sorted(needed))}{extra}, nothing else."
            )
        if any(not isinstance(value, str | int | float | bool) for value in args.values()):
            raise WorkflowError(f"Step {number}: every value must be text, a number or true/false.")
        if tool == "App" and args["mode"] not in ("launch", "switch"):
            raise WorkflowError(f"Step {number}: App can only launch or switch in a workflow.")
        checked.append({"tool": tool, "args": dict(args)})
    return checked


def inputs_of(steps: list[dict[str, Any]]) -> list[str]:
    """Return the names of the inputs that the steps use, in order."""
    found = [
        name
        for step in steps
        for value in step["args"].values()
        if isinstance(value, str)
        for name in _INPUT.findall(value)
    ]
    return list(dict.fromkeys(found))


def fill(steps: list[dict[str, Any]], inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """Put the inputs into the steps. A value is used as it is, also if it holds braces.

    Raises:
        WorkflowError: If an input is missing or unknown.
    """
    wanted = inputs_of(steps)
    missing = [name for name in wanted if name not in inputs]
    unknown = sorted(set(inputs) - set(wanted))
    if missing or unknown:
        parts = [f"missing: {', '.join(missing)}"] if missing else []
        parts += [f"not used by it: {', '.join(unknown)}"] if unknown else []
        raise WorkflowError(f"The inputs don't fit this workflow ({'; '.join(parts)}).")

    def put(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        return _INPUT.sub(lambda match: str(inputs[match[1]]), value)

    return [
        {"tool": step["tool"], "args": {key: put(value) for key, value in step["args"].items()}}
        for step in steps
    ]


class WorkflowStore:
    """Reads and writes the workflows of this user."""

    def __init__(self, folder: Path = FOLDER) -> None:
        self.folder = folder

    def _path(self, name: str) -> Path:
        return self.folder / f"{slug(name)}.json"

    def names(self) -> list[str]:
        """Return the names of all saved workflows."""
        if not self.folder.is_dir():
            return []
        return sorted(p.stem for p in self.folder.glob("*.json") if _NAME.fullmatch(p.stem))

    def save(self, name: str, steps: Any, description: str = "", overwrite: bool = False) -> str:
        """Save a workflow and return the name it is saved under.

        Raises:
            WorkflowError: If the steps are wrong, or the name is taken.
        """
        path, checked = self._path(name), check_steps(steps)
        if path.exists() and not overwrite:
            raise WorkflowError(f"'{path.stem}' exists already. Pass overwrite=True to replace it.")
        self.folder.mkdir(parents=True, exist_ok=True)
        content = {"description": description.strip()[:300], "steps": checked}
        # Written beside it first, so a crash can't leave half a workflow.
        draft = path.with_suffix(".tmp")
        draft.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", "utf-8")
        draft.replace(path)
        return path.stem

    def load(self, name: str) -> dict[str, Any]:
        """Return a workflow with its description and checked steps.

        Raises:
            WorkflowError: If there is none, or the file was edited into something wrong.
        """
        path = self._path(name)
        try:
            content = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            known = ", ".join(self.names()) or "none yet"
            raise WorkflowError(f"There is no workflow '{path.stem}'. Saved: {known}.") from None
        except ValueError as error:
            raise WorkflowError(f"{path} is not valid JSON: {error}") from None
        if not isinstance(content, dict):
            raise WorkflowError(f"{path} does not hold a workflow.")
        return {
            "description": str(content.get("description", "")),
            "steps": check_steps(content.get("steps")),
        }

    def delete(self, name: str) -> str:
        """Delete a workflow and return its name."""
        self.load(name)
        path = self._path(name)
        path.unlink()
        return path.stem
