"""Process tool — list and kill running processes."""

from typing import Literal

from winaloftlive.desktop.utils import as_bool
from winaloftlive import process


def register(toolbox, *, get_desktop):
    @toolbox.tool(
        name="Process",
        description='List or kill processes. Keywords: process, task manager, running tasks, kill, terminate, PID, CPU, memory. mode="list" filters, sorts and limits the listing; mode="kill" terminates by PID or name, and a PID is safer. Ask the user before ending one of their programs, unless they already agreed.',
    )
    def process_tool(
        mode: Literal["list", "kill"],
        name: str | None = None,
        pid: int | None = None,
        sort_by: Literal["memory", "cpu", "name"] = "memory",
        limit: int = 20,
        force: bool | str = False,
    ) -> str:
        try:
            if mode == "list":
                return process.list_processes(name=name, sort_by=sort_by, limit=limit)
            elif mode == "kill":
                force = as_bool(force, "force")
                return process.kill_process(name=name, pid=pid, force=force)
            else:
                return 'Error: mode must be either "list" or "kill".'
        except Exception:
            raise
