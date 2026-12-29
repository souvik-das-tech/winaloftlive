# Third-party notices

## Code in this repository

### Windows-MCP

- Source: https://github.com/CursorTouch/Windows-MCP
- Copyright (c) 2025 Jeomon George
- License: MIT. The text and the original copyright notice are in [LICENSE.md](LICENSE.md).
- Used for: the engine that reads and controls Windows, in `desktop/`, `tree/`, `uia/`, `tools/`, `filesystem/`, `powershell/`, `process/`, `registry/` and other packages under `src/winaloftlive/`, and most of the tests.
- Changes: taken from commit `cbb8464` (version 0.9.1). The MCP server, its transports and its telemetry were removed, the packages were renamed, and features and fixes were added.

### Python-UIAutomation-for-Windows (uiautomation)

- Source: https://github.com/yinkaisheng/Python-UIAutomation-for-Windows
- Author: yinkaisheng
- License: Apache License 2.0. The text is in [LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt).
- Files: `controls.py`, `core.py`, `enums.py` and `patterns.py` in `src/winaloftlive/uia/`
- Changes: the files were modified for Windows-MCP, and again for WinAloftLive.

### Opensky

- Source: https://github.com/saadkamal/opensky
- Copyright (c) 2026 Saad Kamal and Opensky contributors
- License: MIT. The text is in [LICENSES/Opensky-MIT.txt](LICENSES/Opensky-MIT.txt).
- Files with adapted parts:
  - `src/winaloftlive/live/session.py`: how a Gemini Live session is set up and how turns are handled
  - `src/winaloftlive/live/prompt.py`: parts of the instructions for the model
  - `src/winaloftlive/desktop/pointer_overlay.py`: how `place_numbers` chooses a place for each number
- Opensky also inspired the floating bar, the pointer, the background clicks, the questions before risky steps, the risk that the model declares for each step, the checks around a click and the typed commands that need no AI. Its artwork is not included.

## Libraries in the packaged app

The installer contains the Python packages from `pyproject.toml`, Python itself and PyInstaller's start program. Their licenses are in the `licenses` folder of the installed app, with a list in `PACKAGES.txt`.

### Qt and PySide6 (LGPL-3.0)

The packaged app uses Qt 6 and PySide6, Copyright (C) The Qt Company Ltd. and other contributors, under the GNU Lesser General Public License version 3. The texts are in [LICENSES/LGPL-3.0.txt](LICENSES/LGPL-3.0.txt) and [LICENSES/GPL-3.0.txt](LICENSES/GPL-3.0.txt).

- They are not modified. The version is in `licenses\PACKAGES.txt`.
- Source of Qt: https://download.qt.io/official_releases/qt/
- Source of PySide6 and Shiboken: https://download.qt.io/official_releases/QtForPython/pyside6/
- Third-party code inside Qt: https://doc.qt.io/qt-6/licenses-used-in-qt.html
- They are separate DLL and PYD files in `_internal\PySide6` and `_internal\shiboken6`. You may replace them with your own compatible builds, and you may reverse engineer the app to debug such changes. You can also build the whole app yourself: see [docs/BUILDING.md](docs/BUILDING.md).

### certifi (MPL-2.0)

The list of certificate authorities comes from certifi, unmodified. Source: https://github.com/certifi/python-certifi

## Trademarks

Windows is a trademark of Microsoft. Google and Gemini are trademarks of Google LLC. Qt is a trademark of The Qt Company Ltd. WinAloftLive is an independent project and is not affiliated with, or endorsed by, any of them.
