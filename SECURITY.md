# Security and privacy

## Report a problem

Please do not open a public issue for a security problem. Use [Report a vulnerability](https://github.com/souvik-das-tech/winaloftlive/security/advisories/new). Do not include real keys or personal data. Only the newest version gets fixes.

## What the app can do

WinAloftLive has the same rights as your Windows user. It can read and change your files, run PowerShell commands and use every program you are signed in to. There is no sandbox and no undo.

- It asks before steps it recognizes as risky. This is a help, not a guarantee: it judges by names of buttons, by the kind of command and by what Gemini says that a step does.
- Text on a web page, in a mail or in a file can try to give the model instructions ("prompt injection"). Be careful with content you do not trust.
- Do not run it as administrator, and do not switch the questions off on a PC that matters.

## Where data goes

- **Google Gemini:** while the bar shows ● LIVE or a request is handled, pictures of the screen with the active window, your voice, your text and the results of tools. The bar and the setup window are left out of the pictures. Everything else on that screen is included, so close what you do not want to send, or switch on **One window only** in the settings: then all but the window in front is gray, and Gemini does not get the list of the other windows. Tools such as PowerShell can still find out what is open. Your **Instructions** from the settings go along with every conversation.
- **Web pages:** if you ask it to read a page, it loads that page.
- **GitHub:** only when you press **Check for updates**, to read the list of versions.
- **Nobody else:** the project has no server, account or telemetry, and never looks for updates by itself.

What Google does with the data is in the [Gemini API terms](https://ai.google.dev/gemini-api/terms). With unpaid services, Google may use it to improve its products and people may read it.

## What is on your PC

In `%USERPROFILE%\.winaloftlive`:

- `gemini-key.bin`: your key, encrypted with Windows DPAPI for your user. Other users of the PC cannot read it; programs that run as you can.
- `settings.json` and `workflows`
- `winaloftlive.log`: errors and events. It does not contain your key or what you said, but an error can contain a window title or text from a field.

If a key leaks, delete it in [Google AI Studio](https://aistudio.google.com/apikey) and make a new one.
