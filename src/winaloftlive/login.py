"""Opens the app when the user signs in, with the same shortcut as the installer."""

from __future__ import annotations

import sys
from pathlib import Path

import pythoncom
from win32com.shell import shell, shellcon

_NAME = "WinAloftLive.lnk"


def _shortcut() -> Path:
    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, None, 0)) / _NAME


def opens_at_login() -> bool:
    """Return whether the app starts when the user signs in."""
    return _shortcut().is_file()


def open_at_login(on: bool, path: Path | None = None) -> None:
    """Make or remove the shortcut in the Startup folder.

    Raises:
        OSError: Windows did not allow it.
        pythoncom.com_error: Windows did not allow it.
    """
    path = path or _shortcut()
    if not on:
        path.unlink(missing_ok=True)
        return
    program, arguments = Path(sys.executable), ""
    if not getattr(sys, "frozen", False):
        program, arguments = program.with_name("pythonw.exe"), "-m winaloftlive"
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    link.SetPath(str(program))
    link.SetArguments(arguments)
    link.SetWorkingDirectory(str(program.parent))
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(path), 0)
