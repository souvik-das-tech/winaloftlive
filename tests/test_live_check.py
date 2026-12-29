"""Whether a place on the screen is still what Gemini saw."""

import numpy as np
import pytest

from winaloftlive.live import check
from winaloftlive.live.screen import Frame


def frame(gray, windows=(), rect=(0, 0, 1920, 1080)):
    return Frame(b"", rect, np.zeros((54, 96), dtype=np.float32), gray, windows)


def page(level=240):
    gray = np.full((540, 960), level, dtype=np.uint8)
    gray[265:275:3, 440:520] = level - 200  # Something like a word on a button.
    return gray


def test_the_same_picture_and_a_hover_color_are_the_same_place():
    assert check.same_place(frame(page()), frame(page()), 960, 540)
    assert check.same_place(frame(page()), frame(page(220)), 960, 540)


def test_a_moved_button_and_a_dark_window_are_not():
    assert not check.same_place(frame(page()), frame(np.roll(page(), 40, axis=0)), 960, 540)
    empty = np.full((540, 960), 250, dtype=np.uint8)
    assert not check.same_place(frame(empty), frame(empty - 200), 960, 540)


def test_a_change_elsewhere_does_not_matter():
    other = page()
    other[:100] = 0
    assert check.same_place(frame(page()), frame(other), 960, 540)


@pytest.mark.parametrize("point", [(0, 0), (1919, 1079), (-300, 40)])
def test_edges_and_other_displays_do_not_break_it(point):
    assert check.same_place(frame(page()), frame(page()), *point)


def test_the_front_window_at_the_point_counts():
    big, small = (1, (0, 0, 1000, 1000)), (2, (100, 100, 200, 200))
    before, after = frame(page(), (big,)), frame(page(), (small, big))
    assert not check.same_window(before, after, 150, 150)
    assert check.same_window(before, after, 500, 500)


def test_only_the_app_itself_can_confirm_a_click():
    assert check.confirmed("Clicked CheckBox 'Wrap' at (1,2). It is now on.")
    assert not check.confirmed("Single left clicked at (1,2).")
