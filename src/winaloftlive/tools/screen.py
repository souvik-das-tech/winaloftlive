"""Tools that show something on the screen, or copy a part of it."""

import io
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from winaloftlive.desktop import marks, pointer_overlay, screenshot
from winaloftlive.desktop.control import current_stop
from winaloftlive.tools.clipboard import _open_clipboard
from winaloftlive.uia import Rect

_last_request: object = None


def _named(folder: Path, suffix: str) -> Path:
    return folder / f"WinAloftLive-{datetime.now():%Y-%m-%d-%H%M%S}{suffix}"


def copy_image(image) -> None:
    """Put a picture on the clipboard, for old and for new apps."""
    import win32clipboard

    bitmap, png = io.BytesIO(), io.BytesIO()
    image.convert("RGB").save(bitmap, "BMP")
    image.save(png, "PNG")
    _open_clipboard(win32clipboard)
    try:
        win32clipboard.EmptyClipboard()
        # A bitmap file without its 14 bytes of file header.
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, bitmap.getvalue()[14:])
        win32clipboard.SetClipboardData(
            win32clipboard.RegisterClipboardFormat("PNG"), png.getvalue()
        )
    finally:
        win32clipboard.CloseClipboard()


def register(toolbox, *, get_desktop):
    @toolbox.tool(name="Mark", description="Point something out on the user's screen.")
    def mark_tool(
        kind: Literal["label", "box", "line"],
        text: Annotated[
            str, Field(max_length=marks.MAX_TEXT, description="A few words. A label needs them.")
        ] = "",
        loc: list[int] | None = None,
        to: list[int] | None = None,
        label: int | None = None,
        seconds: Annotated[float, Field(ge=2, le=60, description="How long it stays.")] = 10,
    ) -> str:
        global _last_request
        text = " ".join(text.split())
        if (label is None) == (loc is None):
            raise ValueError("Give either a position or a label.")
        if label is not None:
            state = get_desktop().desktop_state
            nodes = state.tree_state.interactive_nodes if state else []
            if not 0 <= label < len(nodes):
                raise ValueError("There is no such label. Call Snapshot first.")
            box = nodes[label].bounding_box
            start, end = (box.left, box.top), (box.right, box.bottom)
            if kind == marks.LINE:
                start = (box.left, box.bottom)
        else:
            if kind != marks.LABEL and to is None:
                raise ValueError("A box and a line need the second point too.")
            start = tuple(loc)
            end = tuple(to or loc)
        if kind == marks.LABEL:
            if not text:
                raise ValueError("A label needs text.")
            start = end = (start[0] + end[0]) // 2, (start[1] + end[1]) // 2
        elif kind == marks.BOX and (abs(start[0] - end[0]) < 4 or abs(start[1] - end[1]) < 4):
            raise ValueError("That box is too small.")
        if current_stop.get() is not _last_request:
            # Marks of one request add up. Those of an earlier one only confuse.
            pointer_overlay.clear_marks()
            _last_request = current_stop.get()
        picture = marks.draw(kind, start, end, text)
        pointer_overlay.show_mark(picture.box, picture.pixels, seconds)
        return (
            f"The owner sees the {kind} for {seconds:g} seconds. Nothing was clicked. "
            "Your pictures don't show it, so don't draw it again."
        )

    @toolbox.tool(
        name="CopyScreen", description="Copy a part of the screen as a picture to the clipboard."
    )
    def copy_screen_tool(
        display: list[int],
        loc: list[int] | None = None,
        to: list[int] | None = None,
        whole_screen: bool = False,
        save: Annotated[
            bool, Field(description="Also save it as a PNG file in the Pictures folder.")
        ] = False,
    ) -> str:
        if whole_screen:
            rect = display
        elif loc is None or to is None:
            # A missing corner must never share more than was asked for.
            raise ValueError("Give both corners, or whole_screen=true.")
        else:
            rect = [min(loc[0], to[0]), min(loc[1], to[1]), max(loc[0], to[0]), max(loc[1], to[1])]
        width, height = rect[2] - rect[0], rect[3] - rect[1]
        if width < 4 or height < 4:
            raise ValueError("That part is too small.")
        image, _ = screenshot.capture(Rect(*rect))
        copy_image(image)
        answer = f"Copied a picture of {width}x{height} pixels to the clipboard."
        if save:
            from platformdirs import user_pictures_path

            path = _named(user_pictures_path(), ".png")
            image.convert("RGB").save(path)
            answer += f" Saved as {path}"
        return answer
