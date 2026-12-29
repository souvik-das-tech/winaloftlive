"""Tools that leave the user's mouse alone: BackgroundClick, BackgroundType and ShowNumbers."""

from typing import Annotated

from pydantic import Field

from winaloftlive.toolkit import on_uia_thread

_WINDOW = Field(
    description="Part of the window's title. Without it, a position uses the window visible there "
    "and name uses the window in front."
)
_NAME = Field(description="The control's exact text, instead of a position or label.")


def _as_target(
    label: int | None, loc: list[int] | None, name: str | None
) -> tuple[int, int] | None:
    """Check that the arguments name one control. Returns the point, if it's one."""
    if sum(value is not None for value in (label, loc, name)) != 1:
        raise ValueError("Give exactly one of: a position, label or name.")
    if loc is None:
        return None
    if len(loc) != 2:
        raise ValueError("A position has two numbers.")
    return loc[0], loc[1]


def register(toolbox, *, get_desktop):
    # Both have a UI Automation thread of their own, so they don't wait for the shared one.
    @toolbox.tool(
        name="BackgroundClick",
        description=(
            "Press a button, link, checkbox, tab, menu or list item without moving the user's "
            "mouse or taking the keyboard, also in a window that is covered. A blue pointer shows "
            "the user the place. One left click only."
        ),
    )
    def background_click_tool(
        label: int | None = None,
        loc: list[int] | None = None,
        name: Annotated[str | None, _NAME] = None,
        window_name: Annotated[str | None, _WINDOW] = None,
    ) -> str:
        point = _as_target(label, loc, name)
        return get_desktop().background_click(
            label=label, loc=point, name=name, window_name=window_name
        )

    @toolbox.tool(
        name="BackgroundType",
        description=(
            "Put text into a text box without taking the user's mouse or keyboard, also in a "
            "window that is covered."
        ),
    )
    def background_type_tool(
        text: str,
        label: int | None = None,
        loc: list[int] | None = None,
        name: Annotated[str | None, _NAME] = None,
        window_name: Annotated[str | None, _WINDOW] = None,
        clear: bool = False,
        press_enter: bool = False,
        brief_focus: Annotated[
            bool,
            Field(
                description="Only when the user is in another window of the same browser: wait "
                "until they pause, take the front for a moment, then give it back."
            ),
        ] = False,
    ) -> str:
        point = _as_target(label, loc, name)
        return get_desktop().background_type(
            text,
            label=label,
            loc=point,
            name=name,
            window_name=window_name,
            clear=clear,
            press_enter=press_enter,
            brief_focus=brief_focus,
        )

    @toolbox.tool(
        name="ShowNumbers",
        description=(
            "Draw a number beside each clickable element on the user's screen, so that they can "
            'say "click 12". Each number is the label to pass to Click, BackgroundClick, Type or '
            "BackgroundType. The user sees the numbers, but your pictures never show them; the "
            "result lists them. They go away after some seconds, on the next input or Snapshot, "
            "or with show=false."
        ),
    )
    @on_uia_thread
    def show_numbers_tool(
        show: bool = True,
        window_name: Annotated[
            str | None,
            Field(
                description="Part of the window's title. Without it, the window in front is numbered."
            ),
        ] = None,
        seconds: Annotated[
            float, Field(ge=1, le=300, description="How long the numbers stay, 1 to 300 seconds.")
        ] = 45,
    ) -> str:
        desktop = get_desktop()
        if not show:
            return desktop.hide_numbers()
        return desktop.show_numbers(window_name=window_name, seconds=seconds)
