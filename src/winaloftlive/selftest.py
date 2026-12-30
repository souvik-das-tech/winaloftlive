"""Checks that a packaged build has everything it needs. It changes nothing on the PC."""

from __future__ import annotations

import ctypes
import json
import sys
import tempfile
import traceback
from collections.abc import Callable
from pathlib import Path


def _key() -> str:
    from winaloftlive.live.key import load_key, save_key

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "key.bin"
        save_key("self-test", path)
        assert load_key(path) == "self-test"
    return "encrypted and read back"


def _windows() -> str:
    from winaloftlive.uia import GetRootControl

    children = GetRootControl().GetChildren()
    assert children
    return f"{len(children)} top-level elements"


def _tools() -> str:
    from winaloftlive.desktop.service import Desktop
    from winaloftlive.live.actions import declarations
    from winaloftlive.tools import build_toolbox

    desktop = Desktop()
    return f"{len(declarations(build_toolbox(lambda: desktop)))} tools"


def _picture() -> str:
    from winaloftlive.live.screen import Camera

    frame = Camera(lambda: 0).grab()
    assert frame
    return "taken"


def _powershell() -> str:
    from winaloftlive.powershell.service import PowerShellExecutor

    output, status = PowerShellExecutor.execute_command("Write-Output ('o' + 'k')")
    assert status == 0 and "ok" in output, output
    return "ran"


def _sound() -> str:
    import sounddevice

    from winaloftlive.live import audio  # noqa: F401

    return sounddevice.get_portaudio_version()[1]


def _interface() -> str:
    from PySide6.QtWidgets import QApplication

    from winaloftlive.ui.bar import Bar
    from winaloftlive.ui.setup import SetupWindow

    qt = QApplication.instance() or QApplication([])
    for window in (Bar(), SetupWindow(lambda key: "")):
        assert not window.grab().isNull()
    return qt.platformName()


def _version() -> str:
    from winaloftlive.updates import version

    assert version()
    return version()


def _clean_children() -> str:
    # A folder set here would make started programs load this app's DLL files.
    text = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetDllDirectoryW(1024, text)
    assert not text.value, text.value
    return "no DLL folder is passed on"


def run_checks(report: str) -> int:
    """Run every check and write the results as JSON. Returns 0 when all passed."""
    checks: dict[str, Callable[[], str]] = {
        "key": _key, "interface": _interface, "windows": _windows, "tools": _tools,
        "picture": _picture, "powershell": _powershell, "sound": _sound,
        "children": _clean_children, "version": _version,
    }  # fmt: skip
    results, failed = {}, False
    for name, check in checks.items():
        try:
            results[name] = f"ok: {check()}"
        except Exception:
            failed = True
            results[name] = "FAILED: " + traceback.format_exc()
    results["packaged"] = str(getattr(sys, "frozen", False))
    Path(report).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return int(failed)
