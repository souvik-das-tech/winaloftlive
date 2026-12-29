"""Words next to a mark stay on the screen and off the thing they are about."""

import pytest

from winaloftlive.desktop.marks import place_caption

BOUNDS = (0, 0, 1000, 800)


@pytest.mark.parametrize("kind", ["label", "box", "line"])
@pytest.mark.parametrize("target", [(0, 0, 40, 20), (960, 780, 1000, 800), (400, 300, 500, 340)])
def test_caption_is_visible_and_beside_the_target(kind, target):
    left, top, right, bottom = place_caption(kind, target, (200, 30), 10, BOUNDS)
    assert 0 <= left and right <= 1000 and 0 <= top and bottom <= 800
    assert bottom <= target[1] or top >= target[3]
