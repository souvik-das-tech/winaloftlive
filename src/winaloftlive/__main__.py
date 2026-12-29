"""Start WinAloftLive."""

import ctypes
import sys


def main() -> None:
    """Run the app. ``--quit`` ends a running one, ``--self-test REPORT`` checks a build."""
    if getattr(sys, "frozen", False):
        # PyInstaller sets this app's DLL folder, and every program we start would inherit it.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    arguments = sys.argv[1:]
    if len(arguments) == 2 and arguments[0] == "--self-test":
        from winaloftlive.selftest import run_checks

        sys.exit(run_checks(arguments[1]))
    from winaloftlive.app import quit_other, run

    sys.exit(quit_other() if arguments == ["--quit"] else run())


if __name__ == "__main__":
    main()
