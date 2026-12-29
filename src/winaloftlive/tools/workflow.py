"""Workflow tool: save, run and record sequences of steps."""

import asyncio
import json
import time
from typing import Annotated, Any, Literal

from pydantic import Field

from winaloftlive.desktop.control import get_controller
from winaloftlive.live.gate import Question
from winaloftlive.toolkit import NotAllowed, ToolError
from winaloftlive.workflow import WorkflowStore, fill, inputs_of
from winaloftlive.workflow.recorder import MAX_SECONDS, recorder

_RETRY_SECONDS = 6.0
_PAUSE_SECONDS = 0.4
# The step before may still be opening what this one needs. Nothing was done in these cases.
_NOT_THERE_YET = (
    "No open window has",
    "No control named",
    "No text box named",
    "has no place on the page yet",
    "is disabled.",
    "did not take the cursor",
)


def _describe(name: str, workflow: dict[str, Any]) -> str:
    needed = inputs_of(workflow["steps"])
    inputs = f"Inputs: {', '.join(needed)}." if needed else "It needs no inputs."
    about = f" {workflow['description']}" if workflow["description"] else ""
    return f"{name} ({len(workflow['steps'])} steps).{about} {inputs}"


def _line(store: WorkflowStore, name: str) -> str:
    try:
        return _describe(name, store.load(name))
    except ValueError as error:
        return f"{name}: can't be used. {error}"


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)
    get_controller().checkpoint_current()


async def _run_step(host: Any, step: dict[str, Any]) -> str:
    """Run one step like a call of the model, so every check and question still applies."""
    end = time.monotonic() + _RETRY_SECONDS
    while True:
        try:
            return await host.step(step["tool"], step["args"])
        except NotAllowed:
            raise
        except Exception as error:
            waiting = step["tool"].startswith("Background") and any(
                part in str(error) for part in _NOT_THERE_YET
            )
            if not waiting or time.monotonic() >= end:
                raise
        await _pause(0.5)


async def _run(host: Any, name: str, steps: list[dict[str, Any]]) -> str:
    done: list[str] = []
    for number, step in enumerate(steps, 1):
        try:
            answer = await _run_step(host, step)
        except Exception as error:
            before = "\n".join(done) or "Nothing was done before it."
            raise ToolError(
                f"'{name}' stopped at step {number} of {len(steps)} ({step['tool']}): {error}\n"
                f"Done so far, and not undone:\n{before}"
            ) from None
        done.append(f"{number}. {answer[:200]}")
        await _pause(_PAUSE_SECONDS)
    return f"'{name}' is done.\n" + "\n".join(done) + "\nCheck the result in the picture."


def _draft_text(steps: list[dict[str, Any]], notes: list[str]) -> str:
    parts = [
        f"Recorded {len(steps)} steps. Not saved yet.",
        json.dumps(steps, indent=1, ensure_ascii=False),
    ]
    if notes:
        parts.append("Could not be recorded:\n" + "\n".join(f"- {note}" for note in notes))
    parts.append(
        "What the user typed was not kept: each text is an input. Tell the user the steps in a "
        "few words and ask for a name if they gave none. Fix names, window titles and what is "
        "missing, then use mode=save."
    )
    return "\n\n".join(parts)


async def _start_recording(host: Any) -> str:
    if recorder.running():
        return "A demonstration is being recorded already. Use record_stop to finish it."
    question = Question(
        "Watch what you click?",
        "It notes the buttons you press and which text boxes you fill in, but not what you type. "
        "The bar shows it until you press Done.\n\n"
        "While LIVE is on, Gemini still sees your screen as usual.",
        voice=True,
    )
    # Asked always, also when risky steps don't need a yes.
    await host.confirm(question)
    recorder.start()
    return (
        f"Recording, for {MAX_SECONDS // 60} minutes at most. Tell the user to show the steps "
        "and to press Done on the bar, or say so, when finished. Use no other tool until then."
    )


def _stop_recording() -> str:
    draft = recorder.stop()
    if draft is None:
        raise ToolError("Nothing was recorded. Use record_start first.")
    if recorder.error:
        draft.notes.append(f"The recording ended early ({recorder.error}).")
    if not draft.steps:
        notes = "\n".join(f"- {note}" for note in draft.notes)
        return f"No steps were recorded.\n{notes}".strip()
    return _draft_text(draft.steps, draft.notes)


def register(toolbox, *, get_desktop, store: WorkflowStore | None = None):
    store = store or WorkflowStore()

    @toolbox.tool(
        name="Workflow",
        description=(
            "Save steps under a name and run them again later, or learn them by watching the "
            "user. Modes: list; show; save (steps, description); run (inputs); delete; "
            "record_start, when the user wants to show how it is done; and record_stop once they "
            "are finished, which returns a draft to check and save. Write {{name}} in a step for "
            "a value that differs each time, and never save passwords or private text. A run "
            "stops at the first step that fails, and risky steps still ask the user."
        ),
    )
    async def workflow_tool(
        mode: Literal["list", "show", "save", "run", "delete", "record_start", "record_stop"],
        name: Annotated[
            str | None, Field(description="Letters a-z, numbers and hyphens: send-report.")
        ] = None,
        steps: Annotated[
            str | None,
            Field(
                description='For save: a JSON list such as [{"tool": "BackgroundType", "args": '
                '{"name": "Search", "window_name": "Notepad", "text": "{{query}}", "clear": true}}]. '
                "Possible tools: App (mode, name), BackgroundClick (name, window_name), "
                "BackgroundType (name, window_name, text), Shortcut (shortcut), Wait (duration), "
                "WaitFor (condition, text, window_name). No positions and no labels."
            ),
        ] = None,
        inputs: Annotated[
            str | None,
            Field(description='For run: a JSON object with each input, such as {"query": "tickets"}.'),
        ] = None,
        description: str = "",
        overwrite: bool = False,
    ) -> str:
        if mode == "record_start":
            return await _start_recording(toolbox.host)
        if mode == "record_stop":
            return await asyncio.to_thread(_stop_recording)
        if mode == "list":
            saved = [_line(store, saved_name) for saved_name in store.names()]
            return "\n".join(saved) or "No workflows are saved yet."
        if not name:
            raise ValueError(f"mode={mode} needs a name.")
        if mode == "save":
            saved_name = store.save(name, steps, description, overwrite)
            return f"Saved. {_describe(saved_name, store.load(saved_name))}"
        if mode == "delete":
            return f"Deleted the workflow '{store.delete(name)}'."
        workflow = store.load(name)
        if mode == "show":
            shown = json.dumps(workflow["steps"], indent=1, ensure_ascii=False)
            return f"{_describe(name, workflow)}\n{shown}"
        try:
            values = json.loads(inputs) if inputs else {}
        except ValueError:
            values = None
        if not isinstance(values, dict):
            raise ValueError('inputs must look like {"query": "tickets"}.')
        return await _run(toolbox.host, name, fill(workflow["steps"], values))
