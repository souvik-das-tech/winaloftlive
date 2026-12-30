"""Typed commands that need no AI: scrolling, a new tab, a single key, opening a common app.

A command counts only if every single word is known. "Scroll down to the comments" or "don't
open Chrome" has a word that is not, and goes to Gemini. Spoken requests always go to Gemini,
because its transcript arrives in pieces and mishears words. But when Gemini has done exactly
what such a command says, the request is complete, and nobody has to ask it again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from winaloftlive.live.answer import words_of

SCROLL, TAB, APP, KEY = "scroll", "tab", "app", "key"


@dataclass(frozen=True)
class Command:
    """What to do."""

    kind: str
    #: The direction, the key, or the name of the app.
    what: str = ""
    #: Wheel steps.
    amount: int = 0

    def reply(self) -> str:
        """Return what to tell the user when it is done."""
        if self.kind == SCROLL:
            return f"Scrolled {self.what}."
        if self.kind == TAB:
            return "Opened a new tab."
        if self.kind == KEY:
            return f"Pressed {self.what.capitalize()}."
        return f"Opened {self.what}."

    def is_done_by(self, name: str, args: dict[str, Any]) -> bool:
        """Return whether this one call does all of it. Opening an app needs a look afterwards."""
        if self.kind == SCROLL:
            return (
                name == "Scroll"
                and args.get("type", "vertical") == "vertical"
                and args.get("direction", "down") == self.what
            )
        wanted = {TAB: "ctrl+t", KEY: self.what}.get(self.kind)
        keys = "".join(str(args.get("shortcut") or "").casefold().split())
        return name == "Shortcut" and wanted is not None and keys == wanted


def _set(words: str) -> frozenset[str]:
    # Written the way ``words_of`` returns them.
    return frozenset(words_of(words))


_SCROLL = _set("scroll স্ক্রল স্ক্রোল स्क्रॉल")
_DOWN = _set("down niche নিচে নীচে ডাউন neeche नीचे डाउन")
_UP = _set("up upore opore উপরে ওপরে আপ upar ऊपर अप")
_LITTLE = _set("little bit slightly ektu aktu একটু thoda थोड़ा")
_NEW = _set("new notun নতুন naya नया")
_TAB = _set("tab ট্যাব ট্যাব टैब")
_OPEN = _set(
    "open launch start kholo khulo kholen khulun খোলো খুলো খোলেন খুলুন ওপেন খুলে "
    "khol kholiye खोलो खोलिए खोल ओपन"
)
_PRESS = _set("press hit tap chapo chapun চাপো চাপুন চাপ dabao dabaiye दबाओ दबाइए दबाएं")
_KEYS = {
    **dict.fromkeys(_set("enter এন্টার एंटर"), "enter"),
    **dict.fromkeys(_set("space spacebar স্পেস स्पेस"), "space"),
}
_FILLER = _set(
    "please pls plz the a an app vai bhai koro koren korun kor dao den din "
    "করো করেন করুন কর দাও দেন দিন ভাই প্লিজ অ্যাপ karo kar kariye do करो कर करिए दो"
)
_KEY_WORDS = _set("key button bar")
_APPS = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "ক্রোম": "Google Chrome",
    "edge": "Microsoft Edge", "microsoft edge": "Microsoft Edge",
    "firefox": "Firefox",
    "notepad": "Notepad", "নোটপ্যাড": "Notepad",
    "calculator": "Calculator", "ক্যালকুলেটর": "Calculator",
    "file explorer": "File Explorer", "explorer": "File Explorer", "files": "File Explorer",
    "settings": "Settings", "সেটিংস": "Settings",
    "word": "Word", "excel": "Excel", "powerpoint": "PowerPoint", "outlook": "Outlook",
    "whatsapp": "WhatsApp", "হোয়াটসঅ্যাপ": "WhatsApp",
    "telegram": "Telegram", "teams": "Microsoft Teams", "discord": "Discord", "slack": "Slack",
    "spotify": "Spotify", "paint": "Paint",
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code",
}  # fmt: skip
_APPS = {" ".join(words_of(spoken)): name for spoken, name in _APPS.items()}


def parse(text: str) -> Command | None:
    """Return the command that this is, or None if Gemini should read it."""
    if len(text) > 60:
        return None
    words = [word for word in words_of(text) if word not in _FILLER]
    said = set(words)
    if said & _SCROLL:
        down, up = bool(said & _DOWN), bool(said & _UP)
        if down == up or said - _SCROLL - _DOWN - _UP - _LITTLE:
            return None
        return Command(SCROLL, "down" if down else "up", 2 if said & _LITTLE else 5)
    if said & _NEW and said & _TAB:
        return None if said - _NEW - _TAB - _OPEN else Command(TAB)
    if said & _PRESS:
        keys = [word for word in words if word not in _PRESS and word not in _KEY_WORDS]
        key = _KEYS.get(keys[0]) if len(keys) == 1 else None
        return Command(KEY, key) if key else None
    if said & _OPEN:
        app = _APPS.get(" ".join(word for word in words if word not in _OPEN))
        return Command(APP, app) if app else None
    return None
