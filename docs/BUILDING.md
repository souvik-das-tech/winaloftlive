# Build and run from source

You need 64-bit Windows 10 or 11, [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv downloads Python 3.14 and the packages.

```powershell
git clone https://github.com/souvik-das-tech/winaloftlive
cd winaloftlive
```

## Build the EXE and the installer

1. Install Inno Setup 6, once:

   ```powershell
   winget install JRSoftware.InnoSetup
   ```

2. Build:

   ```powershell
   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
   ```

It takes a few minutes and makes:

| File | What it is |
| --- | --- |
| `dist\WinAloftLive\WinAloftLive.exe` | The app. It needs the whole folder around it. |
| `dist\WinAloftLive-Setup-<version>.exe` | The installer, one file to share. |
| `dist\WinAloftLive-Setup-<version>.exe.sha256` | Its checksum. |

Add `-NoInstaller` to make only the app; then you do not need Inno Setup.

What the script does:

1. Installs the exact package versions from `uv.lock`.
2. Runs PyInstaller with `packaging\winaloftlive.spec`.
3. Copies the license of every package into `licenses`.
4. Starts the new EXE with `--self-test`, which checks the key storage, the windows, the tools, a screenshot, PowerShell and the sound library, and stops the build if one fails.
5. Runs Inno Setup with `packaging\installer.iss`.

The build never includes your key: it comes from the setup window of the installed app. If you share a build, share the installer or the whole folder with `licenses`, because the licenses of Qt and others require it.

## Make a release

Change `version` in `pyproject.toml`, run `uv lock`, run the tests, build, install the result on a PC and try it. Then:

```powershell
gh release create v<version> dist\WinAloftLive-Setup-<version>.exe dist\WinAloftLive-Setup-<version>.exe.sha256
```

## Run without building

```powershell
uv sync --no-dev
uv run --no-dev winaloftlive
```

Paste your key in the setup window, as in the installed app. For development you can instead copy `.env.example` to `.env` and put the key there; Git ignores that file. A key saved in the setup window comes first.

`scripts\make-shortcut.ps1` puts a shortcut to the source version on the desktop and in the Start menu.

## Test

```powershell
uv run ruff check .
uv run pytest
```
