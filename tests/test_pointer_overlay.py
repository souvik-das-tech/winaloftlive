"""The blue pointer's artwork and the places of the numbers, without any window."""

import pytest

from winaloftlive.desktop import pointer_overlay as po

SCREEN = (0, 0, 400, 300)
SIZE = (20, 16)


def _place(*boxes, bounds=SCREEN):
    badges = [po.Badge(number, box) for number, box in enumerate(boxes)]
    return po.place_numbers(badges, bounds, [SIZE] * len(badges))


def test_a_number_goes_beside_its_element():
    left, top, right, bottom = _place((100, 100, 180, 130))[0]
    assert right <= 100
    assert (top + bottom) // 2 == 115


def test_a_number_stays_on_the_screen():
    for box in ((0, 0, 60, 20), (0, 0, 400, 300), (390, 290, 400, 300)):
        left, top, right, bottom = _place(box)[0]
        assert left >= 0 and top >= 0 and right <= 400 and bottom <= 300


def test_numbers_never_cover_each_other():
    placed = list(_place(*[(50 + 12 * i, 50, 60 + 12 * i, 60) for i in range(20)]).values())
    assert placed
    for index, box in enumerate(placed):
        assert not any(po._overlaps(box, other) for other in placed[index + 1 :])


def test_the_same_place_gets_one_number():
    whole = (0, 0, 400, 300)
    assert list(_place(whole, whole)) == [0]


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_the_pointer_tip_is_drawn_at_its_hot_spot(scale):
    size, tip, pixels = po._pointer_bitmap(scale)
    assert len(pixels) == size * size * 4
    inside = pixels[((tip + 2) * size + tip + 1) * 4 + 3]
    assert inside > 200


def test_clearing_needs_no_thread(monkeypatch):
    overlay = po._Overlay()
    monkeypatch.setattr(po, "_overlay", overlay)

    assert po.clear_numbers() is False
    assert overlay.thread is None
