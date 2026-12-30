"""One window only: nothing else may be in the picture."""

from winaloftlive.live import screen
from winaloftlive.live.prompt import instructions


def test_only_the_window_in_front_is_shown(monkeypatch):
    monkeypatch.setattr(screen, "belongs_to", lambda window, front: window == front)
    monkeypatch.setattr(screen, "seen_bounds", lambda window: (12, 12, 48, 48))
    # Front to back: a small one on top, the one in use, a big one behind.
    windows = ((3, (30, 30, 40, 40)), (1, (10, 10, 50, 50)), (2, (-20, -20, 100, 100)))
    shown = screen.shown_part(windows, 1, (0, 0, 80, 60))
    assert shown.shape == (60, 80)
    assert shown[20, 20] and shown[45, 45]
    assert not shown[35, 35]  # Covered by another window.
    assert not shown[11, 11]  # The invisible border.
    assert not shown[5, 5] and not shown[55, 70]


def test_without_a_window_nothing_is_shown():
    assert not screen.shown_part((), 0, (0, 0, 80, 60)).any()


def test_wishes_come_with_the_safety_rules():
    text = instructions([], "Keep mails short.")
    assert text.index("Safety:") < text.index("Keep mails short.")
    assert "standing wishes" not in instructions([], "  ")
