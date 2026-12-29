# Contributing

Thanks for helping. For a larger change, open an issue first so that we can agree on it.

1. Set up the project as in [docs/BUILDING.md](docs/BUILDING.md).
2. Make the change, with a test for it.
3. Run `uv run ruff check .` and `uv run pytest`.
4. Open a pull request that says what changed and how you tried it.

Please keep to these rules:

- No telemetry, and no new place that data is sent to, without a decision in an issue first.
- A tool that acts must be covered by `desktop/approval.py`, so that the user is asked.
- Never put a key, a log or a screenshot with personal data in an issue or a commit.
- Say how large a new dependency is and which license it has. GPL and AGPL code cannot be added.
- If you take code from another project, keep its notice and add it to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Where things are

Under `src/winaloftlive`:

- `app.py`, `ui/`: the bar, setup window, tray and shortcut
- `live/session.py`: the WebSocket to Gemini, the screen stream and turns
- `live/actions.py`: what Gemini can do, and its 0-1000 grid turned into pixels
- `live/key.py`: saves and checks the key
- `live/gate.py`, `desktop/approval.py`: when to ask
- `desktop/`, `tree/`, `uia/`, `tools/`: reads and controls Windows
- `workflow/`: saved and demonstrated tasks

Your contribution is licensed under the [MIT license](LICENSE.md) of the project.
