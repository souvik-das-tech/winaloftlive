"""The small in-process registry that holds the desktop tools.

A tool is a plain function. Its signature becomes the JSON schema that Gemini sees, and the
arguments that come back are checked against the same signature before anything runs.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from winaloftlive.infrastructure.thread_affinity import run_uia_affine


class ToolError(Exception):
    """A tool could not do what was asked. The message is meant for the model."""


class NotAllowed(ToolError):
    """The user has to decide, and did not say yes. Another way would be wrong too."""


def on_uia_thread(func: Callable[..., Any]) -> Callable[..., Any]:
    """Run a synchronous tool on the one thread that owns UI Automation."""

    @wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        return await run_uia_affine(func, *args, **kwargs)

    return wrapper


@dataclass(frozen=True)
class Tool:
    """One registered tool."""

    name: str
    description: str
    func: Callable[..., Any]
    model: type[BaseModel]

    def schema(self) -> dict[str, Any]:
        """Return the JSON schema of the arguments."""
        return self.model.model_json_schema()

    async def call(self, arguments: dict[str, Any]) -> Any:
        """Check the arguments and run the tool off the event loop.

        Raises:
            ToolError: The arguments do not fit the tool.
        """
        try:
            parsed = self.model.model_validate(arguments)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, item['loc'])) or 'arguments'}: {item['msg']}"
                for item in error.errors()
            )
            raise ToolError(f"Wrong arguments for {self.name}. {problems}") from error
        values = {name: getattr(parsed, name) for name in parsed.model_fields_set}
        if inspect.iscoroutinefunction(self.func):
            return await self.func(**values)
        context = contextvars.copy_context()
        return await asyncio.to_thread(context.run, lambda: self.func(**values))


class Toolbox:
    """Tools by name."""

    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}
        #: Runs steps and asks the user. ``Actions`` puts itself here for the Workflow tool.
        self.host: Any = None

    def tool(self, *, name: str, description: str) -> Callable[[Callable[..., Any]], Any]:
        """Register the decorated function as a tool."""

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            original = inspect.unwrap(func)
            hints = get_type_hints(original, include_extras=True)
            fields: dict[str, Any] = {}
            for parameter in inspect.signature(original).parameters.values():
                default = ... if parameter.default is parameter.empty else parameter.default
                fields[parameter.name] = (hints.get(parameter.name, Any), default)
            model = create_model(
                f"{name}Arguments", __config__=ConfigDict(extra="forbid"), **fields
            )
            self.tools[name] = Tool(name, description, func, model)
            return func

        return decorator
