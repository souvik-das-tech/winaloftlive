"""Settings on disk."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from winaloftlive.desktop.approval import MODES, NEVER, RISKY

logger = logging.getLogger(__name__)

TRAY, TASKBAR, BOTH = "tray", "taskbar", "both"
PLACES = (TRAY, TASKBAR, BOTH)
MAX_INSTRUCTIONS = 2000

DATA_DIR = Path.home() / ".winaloftlive"
SETTINGS_FILE = DATA_DIR / "settings.json"


@dataclass
class Settings:
    """What the user can change. Everything has a working default."""

    model: str = "gemini-4-live"
    hotkey: str = "Ctrl+Alt+Space"
    voice_replies: bool = False
    #: When to ask first: risky, always or never.
    ask_before: str = RISKY
    #: Where the app shows itself: tray, taskbar or both.
    show_in: str = TRAY
    #: Gemini sees only the window in front.
    one_window: bool = False
    #: The app's pointer moves slowly enough to follow.
    slower_mouse: bool = False
    #: What the user always wants, in their own words. Goes to Gemini.
    instructions: str = ""
    #: Milliseconds of silence that end a spoken request.
    silence_ms: int = 500
    bar_x: int | None = None
    bar_y: int | None = None

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> Settings:
        """Read the settings; anything missing or of the wrong type keeps its default."""
        settings = cls()
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return settings
        except (OSError, ValueError) as error:
            logger.warning("Could not read %s: %s", path, error)
            return settings
        if not isinstance(saved, dict):
            return settings
        for field in fields(cls):
            value = saved.get(field.name)
            default = getattr(settings, field.name)
            expected = int if default is None else type(default)
            if type(value) is expected:
                setattr(settings, field.name, value)
        if saved.get("ask_before_risky") is False and "ask_before" not in saved:
            settings.ask_before = NEVER  # How the setting was written before.
        if settings.ask_before not in MODES:
            settings.ask_before = RISKY
        if settings.show_in not in PLACES:
            settings.show_in = TRAY
        settings.instructions = settings.instructions[:MAX_INSTRUCTIONS]
        return settings

    def save(self, path: Path = SETTINGS_FILE) -> None:
        """Write the settings, replacing the old file in one step."""
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_suffix(".tmp")
        draft.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(draft, path)
