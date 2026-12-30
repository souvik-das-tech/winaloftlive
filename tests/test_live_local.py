"""Which typed commands are done without Gemini."""

import pytest

from winaloftlive.live.local import Command, parse

DOWN, UP = Command("scroll", "down", 5), Command("scroll", "up", 5)


@pytest.mark.parametrize(
    ("text", "command"),
    [
        ("Scroll down.", DOWN),
        ("please scroll up", UP),
        ("scroll down a little", Command("scroll", "down", 2)),
        ("niche scroll koro", DOWN),
        ("নিচে স্ক্রল করো", DOWN),
        ("একটু উপরে স্ক্রল করুন", Command("scroll", "up", 2)),
        ("नीचे स्क्रॉल करो", DOWN),
        ("open a new tab", Command("tab")),
        ("নতুন ট্যাব খোলো", Command("tab")),
        ("Open Chrome", Command("app", "Google Chrome")),
        ("vs code kholo", Command("app", "Visual Studio Code")),
        ("ক্যালকুলেটর খোলো", Command("app", "Calculator")),
        ("Press Enter", Command("key", "enter")),
        ("hit the space bar", Command("key", "space")),
        ("এন্টার চাপো", Command("key", "enter")),
    ],
)
def test_simple_commands(text, command):
    assert parse(text) == command


@pytest.mark.parametrize(
    "text",
    [
        "",
        "scroll",
        "scroll up and down",
        "scroll down to the comments",
        "press enter twice",
        "don't press enter",
        "press delete",
        "press save",
        "don't scroll down",
        "নিচে স্ক্রল করো না",
        "close the new tab",
        "open a new tab and search for shoes",
        "open chrome and go to gmail",
        "open the word document",
        "don't open chrome",
        "chrome kholo na",
        "open cmd",
        "open",
        "chrome",
        "how do I open Chrome?",
    ],
)
def test_everything_else_goes_to_gemini(text):
    assert parse(text) is None
