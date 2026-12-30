# WinAloftLive

Talk or type to your Windows PC, and it does the work. WinAloftLive shows your screen to Google Gemini Live, which then clicks, types, scrolls, opens apps and works with files for you.

![The bar while it works](docs/images/bar.png)

- **Speak or type** in your own language, from any app, with `Ctrl+Alt+Space`.
- **It has its own pointer.** In most apps it clicks, types and scrolls without taking your mouse, also in a window behind yours.
- **It asks first** before steps it recognizes as risky, such as paying, sending, deleting or running commands.
- **It shows you where things are.** Ask "where is the Save button?" and it points at it.
- **It learns routines.** Save a task as a workflow, or show it the steps once.
- **You use your own Gemini key.** There is no account with us, no server of ours and no telemetry.

> [!WARNING]
> This is an early version of a program that controls your PC. An AI model can misunderstand you or be misled by text on the screen. Watch what it does, keep backups, and do not leave it alone with important work. Press `Ctrl+Alt+Space` or `Esc` to stop it.

## Install

You need 64-bit Windows 10 (version 1809 or later) or Windows 11, internet, and a Google account to get a key.

1. Download `WinAloftLive-Setup-<version>.exe` from [Releases](https://github.com/souvik-das-tech/winaloftlive/releases) and run it. It needs no administrator rights.
2. Open WinAloftLive. The setup window appears.
3. Press **Open Google AI Studio**, create an API key and copy it.
4. Press **Paste**, then **Check and start**. That is all.

<img src="docs/images/setup.png" width="480" alt="The setup window, where you paste your Gemini key">

The installer is not signed yet, so Windows may show "Windows protected your PC". Check that you downloaded it from this repository, compare the file with the `.sha256` file next to it if you like, then choose **More info** and **Run anyway**.

To change the key later, press the settings button in the bar and choose **More**, **Set up again**.

## Use

| To do this | Do that |
| --- | --- |
| Start talking, or stop everything | `Ctrl+Alt+Space` |
| Type a request | Write in the bar and press `Enter` |
| Stop and hide the bar | `Esc` in the bar |
| Hear the answers | Speaker button in the bar |
| Shortcut, asking rules, instructions, key and more | Settings button next to the microphone |
| New conversation, quit | Right-click the tray icon, or **More** in the settings |

Try: *"Open Notepad and write a shopping list"*, *"Where do I change the wallpaper?"*, *"Show numbers"* and then *"Click 12"*.

The [user guide](docs/USER_GUIDE.md) explains workflows, background work, settings and problems.

## Privacy

- While the bar shows **● LIVE**, or while it handles a request, your screen, your voice and your text go to Google Gemini. What tools return, such as the text of a file you asked about, goes there too.
- **With a free key, Google may use this data to improve its products, and people may read it.** Google asks you not to send sensitive, confidential or personal information to its unpaid services. A key from a project with billing is treated differently. Read the [Gemini API terms](https://ai.google.dev/gemini-api/terms).
- The key is saved on your PC, encrypted for your Windows user, and is sent only to Google.

More in [SECURITY.md](SECURITY.md).

## Google's rules

You use the Gemini API under your own key and your own agreement with Google. Its terms say, among other things, that you must be 18 or older and in an [available region](https://ai.google.dev/gemini-api/docs/available-regions). Apps offered to users in the European Economic Area, Switzerland or the United Kingdom may use only Google's paid services, so use a key from a project with billing there. Google may charge you for a paid key; see its [prices](https://ai.google.dev/gemini-api/docs/pricing).

## Build it yourself

With [uv](https://docs.astral.sh/uv/) and [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed:

```powershell
git clone https://github.com/souvik-das-tech/winaloftlive
cd winaloftlive
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This makes the app and the installer in `dist`. [docs/BUILDING.md](docs/BUILDING.md) has the details, and how to run from source.

## Contribute

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems [privately](SECURITY.md).

## Credits and license

The engine that controls Windows comes from [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) by Jeomon George, which includes code from [uiautomation](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) by yinkaisheng. Parts of the live session, and the idea of the bar, come from [Opensky](https://github.com/saadkamal/opensky) by Saad Kamal.

[MIT](LICENSE.md), except the files from uiautomation, which are under [Apache-2.0](LICENSES/Apache-2.0.txt). The packaged app also contains Qt under LGPL-3.0 and other libraries. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) has the full list.

WinAloftLive is an independent project. It is not affiliated with, or endorsed by, Google or Microsoft.
