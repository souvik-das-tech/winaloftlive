# User guide

## The bar

Press `Ctrl+Alt+Space` in any app and speak. Press it again to stop everything. If another program already uses that shortcut, WinAloftLive takes `Ctrl+Shift+Space` or `Ctrl+Alt+L`; the settings show which one.

- **● LIVE** means that your screen and microphone are going to Google Gemini. It switches off after 3 minutes of silence.
- The white button stops the current work. `Esc` or X also hides the bar and the microphone goes off.
- Drag the logo to move the bar.
- Without headphones, the microphone is muted while a spoken answer plays, so that Gemini does not hear itself.

## What you can ask

- **Do something:** "Open Settings and turn on dark mode."
- **Find something:** "Where is the Save button? Show me." It draws a label, box or line, and does not press anything. The marks go away after 10 seconds.
- **Copy part of the screen:** "Copy a picture of this table." Paste it with `Ctrl+V`. Add "and save it" to also get a PNG in your Pictures folder.
- **Numbers:** "Show numbers", then "Click 12".

### Its own pointer

WinAloftLive clicks, opens files, types and scrolls with a pointer of its own, so your mouse stays yours. This also works in a window behind the one you use.

Some things need the real mouse: right clicks, dragging, games, drawing areas and apps with unusual controls. Then it takes the mouse for a moment and puts it back where it was. The same happens when an app accepts a click but nothing changes: the next try there uses the real mouse. Key combinations such as `Ctrl+S` go to the window in front. Keep a small part of a browser window visible, because browsers pause pages that are fully covered.

### Simple commands without Gemini

Type "scroll down", "new tab", "press Enter" or "open Chrome" and WinAloftLive does it by itself, also without internet. This works for common apps, in English, Bengali and Hindi, and only if you type nothing else: "open Chrome and go to Gmail" goes to Gemini. Spoken requests always go to Gemini, but a plain "scroll down", "new tab" or "press Enter" is finished as soon as Gemini has done it, without a spoken reply.

### Workflows

- "Save this task as daily-report", and later "Run daily-report". It asks for text that changes each time.
- "Watch how I do it", press **Allow**, do the steps, then press **Done** in the bar. It keeps which buttons and boxes you used, not what you typed.

## When it asks first

![A question before a risky step](images/question.png)

By default it asks before PowerShell commands, before it writes, moves or deletes files, changes the registry, ends a program or starts an `.exe`, and before it presses buttons such as Pay, Send, Publish or Delete, or Enter in chat and mail apps. No answer within 40 seconds means no.

While the microphone is on, you can say **"No"** to any question. Saying **"Allow"** works for sending, publishing and Enter only. Paying, deleting, commands and programs need a click, because a video or another person could also say "allow".

It recognizes risky buttons by their names. Gemini also has to say for every step whether it pays, sends, deletes, runs a command or is safe, and the stricter of the two counts. Both can be wrong about an unusual button, so keep watching.

### Checks around a click

Right before a click it compares the place with the picture that Gemini saw. If another window or something else is there now, it does not click and looks again. If a click changes nothing on the screen, the steps planned after it are not done. A video or animation counts as a change, so this does not catch everything.

### Change when it asks

Press the settings button next to the microphone, then **Ask before**:

- **Only when it matters**: the steps above.
- **Every step**: you approve each click and keystroke.
- **Never**: it acts without checking with you. A wrong click could send, buy or delete something. **Stop** still works at any time.

A change counts from the next step. The tray menu has the same choice under **Ask before**.

## Settings

Press the settings button next to the microphone.

| Setting | What it does |
| --- | --- |
| Ask before | When it asks you first, see above. |
| Shortcut | Press **Change**, then the new keys, such as `Ctrl+Space`. |
| Show WinAloftLive in | The tray, the taskbar or both. Closing the taskbar button ends the app. |
| Open at login | Starts the app when you sign in to Windows. |

Under **More**:

| Setting | What it does |
| --- | --- |
| What you can say | The commands that work without Gemini. |
| Instructions | What you always want, such as "keep emails short". It goes to Google with your requests, so do not put passwords there. |
| One window only | Gemini sees the window in front, with its menus and dialogs. Everything else is gray. Commands that you ask for can still reach other windows. |
| Slower mouse | The pointer moves slowly enough to follow. |
| Updates | Looks for a newer version when you press the button, and opens its page. It installs nothing by itself. |
| Set up again | Change your Gemini key. |

All of them are also in `%USERPROFILE%\.winaloftlive\settings.json`; quit the app before you change them.

| Name | Values |
| --- | --- |
| `model` | `gemini-4-live`, `gemini-3.8-live` |
| `hotkey` | for example `Ctrl+Alt+Space` |
| `voice_replies` | `true`, `false` |
| `ask_before` | `risky`, `always`, `never` |
| `show_in` | `tray`, `taskbar`, `both` |
| `one_window`, `slower_mouse` | `true`, `false` |
| `instructions` | Your text, up to 2000 characters |
| `silence_ms` | How long you have to be silent before it answers, in milliseconds: `200` to `3000`. Use more if it cuts you off. |

The same folder has `gemini-key.bin` (your encrypted key), `workflows` and `winaloftlive.log`.

## Problems

| What you see | What to do |
| --- | --- |
| "Google did not accept this key" | Copy the whole key again from [Google AI Studio](https://aistudio.google.com/apikey). |
| "The quota of this key is used up" | Wait, or use a key from a project with billing. |
| "Could not reach Google" | Check the internet, VPN and firewall. |
| It does not hear you | Windows Settings > Privacy & security > Microphone: allow desktop apps. |
| The shortcut does nothing | Another program uses it. Hover over the tray icon, or change `hotkey`. |
| It cannot control a window | The window may run as administrator. Windows does not let normal programs control those. |

If you report a bug, read the log before you attach it: error lines can contain window titles or text from a field.

## Update and uninstall

To update, run the new installer. Your key and settings stay.

To uninstall, use Windows Settings > Apps. It asks whether to delete your key, settings and workflows too. You can delete the key itself in Google AI Studio.
