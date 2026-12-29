"""The Gemini key: keep it encrypted on this PC, find it, and check it with Google."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import pywintypes
import requests
import win32crypt

from winaloftlive.live.settings import DATA_DIR

logger = logging.getLogger(__name__)

KEY_FILE = DATA_DIR / "gemini-key.bin"
#: For work on the source code only: the project folder, three levels above this package.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
KEY_NAME = "GEMINI_KEY"
PLACEHOLDER = "your-key-here"
MODEL_URL = "https://generativelanguage.googleapis.com/v1beta/models/"
_NO_PROMPT = 1  # CRYPTPROTECT_UI_FORBIDDEN


def parse_key(text: str) -> str:
    """Return the key from the text of a ``.env`` file, or an empty string."""
    for line in text.lstrip("\ufeff").splitlines():
        name, equals, value = line.strip().removeprefix("export ").partition("=")
        if equals and name.strip() == KEY_NAME:
            value = value.strip().strip("\"'")
            return "" if value == PLACEHOLDER else value
    return ""


def clean_key(text: str) -> str:
    """Return the key from what the user pasted, also when it is a line of a ``.env`` file."""
    return parse_key(text) or "".join(text.split()).strip("\"'")


def save_key(key: str, path: Path = KEY_FILE) -> None:
    """Save the key, encrypted for this Windows user (DPAPI)."""
    secret = win32crypt.CryptProtectData(
        key.encode("utf-8"), "WinAloftLive Gemini key", None, None, None, _NO_PROMPT
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_bytes(secret)
    os.replace(draft, path)


def _saved_key(path: Path) -> str:
    try:
        secret = path.read_bytes()
        return win32crypt.CryptUnprotectData(secret, None, None, None, _NO_PROMPT)[1].decode("utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, pywintypes.error):
        # Copied from another PC or user, or damaged. The user can paste the key again.
        logger.warning("The saved key could not be read")
        return ""


def load_key(path: Path = KEY_FILE, env_file: Path = ENV_FILE) -> str:
    """Return the saved key, else the one from the environment or ``.env``, else nothing."""
    key = _saved_key(path) or os.environ.get(KEY_NAME, "").strip()
    if key or getattr(sys, "frozen", False):
        return key
    try:
        return parse_key(env_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return ""


def check_key(key: str, model: str) -> str:
    """Ask Google whether the key can use the model.

    Returns:
        An empty string if it can, otherwise what to tell the user.
    """
    if not key.isascii() or not key.isprintable() or len(key) < 20:
        return "That does not look like a Gemini key. Copy the whole key and paste it again."
    try:
        # In a header, so that the key is in no address and no log.
        response = requests.get(
            MODEL_URL + model, headers={"x-goog-api-key": key}, timeout=15, allow_redirects=False
        )
    except requests.RequestException as error:
        logger.info("Checking the key failed: %s", type(error).__name__)
        return "Could not reach Google. Check the internet and try again."
    if response.status_code == 200:
        return ""
    logger.info("Checking the key: status %s", response.status_code)
    return {
        400: "Google did not accept this key. Copy it again from Google AI Studio.",
        401: "Google did not accept this key. Copy it again from Google AI Studio.",
        403: "This key is blocked or may not use the Gemini API.",
        404: f"This key cannot use the model {model}.",
        429: "The quota of this key is used up. Try again later or use another key.",
    }.get(response.status_code, f"Google could not check the key ({response.status_code}). Try again.")
