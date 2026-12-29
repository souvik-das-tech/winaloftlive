"""The desktop tools that Gemini can call."""

from collections.abc import Callable
from typing import Any

from winaloftlive.toolkit import Toolbox
from winaloftlive.tools import (
    app,
    background,
    clipboard,
    filesystem,
    input,
    multi,
    notification,
    process,
    registry,
    scrape,
    screen,
    shell,
    snapshot,
    workflow,
)

_MODULES = (
    app,
    snapshot,
    input,
    background,
    screen,
    multi,
    clipboard,
    shell,
    filesystem,
    process,
    registry,
    scrape,
    notification,
    workflow,
)


def build_toolbox(get_desktop: Callable[[], Any]) -> Toolbox:
    """Return every tool, bound to the desktop that ``get_desktop`` returns."""
    toolbox = Toolbox()
    for module in _MODULES:
        module.register(toolbox, get_desktop=get_desktop)
    return toolbox
