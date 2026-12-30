"""Looks for a newer version, only when the user asks for it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import metadata

import requests

_PROJECT = "souvik-das-tech/winaloftlive"
_PAGE = f"https://github.com/{_PROJECT}/releases"
_LIST = f"https://api.github.com/repos/{_PROJECT}/releases?per_page=20"


@dataclass(frozen=True)
class Update:
    """A newer version and the page to get it from."""

    version: str
    page: str


def version() -> str:
    """Return the version of this app, or an empty string."""
    try:
        return metadata.version("winaloftlive")
    except metadata.PackageNotFoundError:
        return ""


def _numbers(text: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, match.groups())) if match else ()


def newest(releases: list[dict], current: str) -> Update | None:
    """Return the newest published version if it is newer than ``current``."""
    tags = [str(item.get("tag_name")) for item in releases if not item.get("draft")]
    best = max(tags, key=_numbers, default="")
    if not _numbers(best) or _numbers(best) <= _numbers(current):
        return None
    return Update(best.removeprefix("v"), f"{_PAGE}/tag/{best}")


def find_update() -> Update | None:
    """Ask GitHub for a newer version.

    Raises:
        requests.RequestException: GitHub could not be reached.
        ValueError: The answer makes no sense.
    """
    answer = requests.get(_LIST, timeout=15, headers={"Accept": "application/vnd.github+json"})
    answer.raise_for_status()
    releases = answer.json()
    if not isinstance(releases, list):
        raise ValueError("GitHub sent something else than a list of releases.")
    return newest(releases, version())
