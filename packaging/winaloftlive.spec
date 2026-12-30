# PyInstaller recipe. packaging/build.ps1 runs it.
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
PACKAGE = ROOT / "src" / "winaloftlive"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
NUMBERS = tuple(int(part) for part in VERSION.split(".")) + (0,)

version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "WinAloftLive contributors"),
            StringStruct("FileDescription", "WinAloftLive"),
            StringStruct("FileVersion", VERSION),
            StringStruct("LegalCopyright", "MIT AND Apache-2.0. See LICENSE.md."),
            StringStruct("OriginalFilename", "WinAloftLive.exe"),
            StringStruct("ProductName", "WinAloftLive"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    [str(PACKAGE / "__main__.py")],
    pathex=[str(ROOT / "src")],
    # The metadata holds the version that the settings show.
    datas=[(str(PACKAGE / "assets"), "winaloftlive/assets"), *copy_metadata("winaloftlive")],
    hiddenimports=["comtypes.stream", "win32timezone"],
    excludes=["tkinter", "pytest", "_pytest", "setuptools", "PySide6.QtQml", "PySide6.QtQuick"],
)


def wanted(item):
    path = Path(item[0])
    # Parts of Qt that this app does not load, and the ASIO builds of PortAudio: they contain
    # Steinberg's ASIO SDK, which has its own license.
    unused = ("opengl32sw", "Qt6Qml", "Qt6Quick", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6OpenGL")
    return not (
        path.name.startswith(unused)
        or "-asio" in path.name
        or path.suffix == ".dylib"
        or "translations" in path.parts
    )


a.binaries = [item for item in a.binaries if wanted(item)]
a.datas = [item for item in a.datas if wanted(item)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # A folder, not one file: the Qt DLL files stay replaceable (LGPL).
    name="WinAloftLive",
    console=False,
    upx=False,
    icon=str(PACKAGE / "assets" / "icon.ico"),
    version=version,
)
COLLECT(exe, a.binaries, a.datas, name="WinAloftLive", upx=False)
