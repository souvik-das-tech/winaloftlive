"""Pictures for Gemini: what is encoded, and how long a step waits for the screen."""

import pytest
from PIL import Image

from winaloftlive.live import screen
from winaloftlive.live.screen import Camera


@pytest.fixture
def camera(monkeypatch):
    camera = Camera(lambda: 0)
    camera.color = 10
    camera.grabs = 0

    def capture(rect, wait=None):
        camera.grabs += 1
        return Image.new("RGB", (200, 100), (camera.color,) * 3), "fake"

    monkeypatch.setattr(camera, "display", lambda: (0, 0, 200, 100))
    monkeypatch.setattr(screen, "windows_now", lambda: ())
    monkeypatch.setattr(screen.screenshot, "capture", capture)
    monkeypatch.setattr(screen.win32api, "GetCursorPos", lambda: (5, 5))
    monkeypatch.setattr(screen.time, "sleep", lambda _: None)
    return camera


def test_an_unchanged_screen_gives_the_same_picture(camera):
    first = camera.grab()
    assert camera.grab().is_same_picture(first)
    camera.color = 200
    assert not camera.grab().is_same_picture(first)


def test_a_moved_pointer_is_a_new_picture(camera, monkeypatch):
    first = camera.grab()
    monkeypatch.setattr(screen.win32api, "GetCursorPos", lambda: (50, 50))
    assert not camera.grab().is_same_picture(first)


def test_other_windows_are_noticed_on_an_unchanged_screen(camera, monkeypatch):
    first = camera.grab()
    encoded = first.data
    windows = ((7, (0, 0, 10, 10)),)
    monkeypatch.setattr(screen, "windows_now", lambda: windows)
    second = camera.grab()
    assert second.windows == windows and first.windows == ()
    assert second.is_same_picture(first) and second.data is encoded


def test_after_a_change_the_first_picture_counts(camera):
    before = camera.grab()
    camera.color, camera.grabs = 200, 0
    assert not camera.after_click(before).looks_like(before)
    assert camera.grabs == 2
