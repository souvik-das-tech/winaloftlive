"""Registry tool — Windows Registry operations."""

from typing import Literal

from winaloftlive import registry
from winaloftlive.registry import RegistryType
from winaloftlive.registry.views import DEFAULT_LIST_MAX_OUTPUT


def register(toolbox, *, get_desktop):
    @toolbox.tool(
        name='Registry',
        description='Read or write the Windows registry. Keywords: registry, regedit, HKEY, HKCU, HKLM, settings, value. Modes get (names the type and value as stored, e.g. ExpandString keeps %VARIABLES%, Binary is .reg hex), set, list, delete. list caps its answer at max_output characters (default 20,000; 0 disables the cap) and notes how to see more when cut. Binary values are decimal/0x bytes or .reg hex; MultiString takes one string per line. Paths use PowerShell form (e.g. HKCU:\\Software\\MyApp) or HKEY_ form; paths not starting with a hive are refused, and delete without a name refuses a whole hive.',
    )
    def registry_tool(
        mode: Literal['get', 'set', 'delete', 'list'],
        path: str,
        name: str | None = None,
        value: str | None = None,
        type: RegistryType = 'String',
        max_output: int = DEFAULT_LIST_MAX_OUTPUT,
    ) -> str:
        try:
            if mode == 'get':
                if name is None:
                    return 'Error: name parameter is required for get mode.'
                return registry.get_value(path=path, name=name)
            elif mode == 'set':
                if name is None:
                    return 'Error: name parameter is required for set mode.'
                if value is None:
                    return 'Error: value parameter is required for set mode.'
                return registry.set_value(path=path, name=name, value=value, reg_type=type)
            elif mode == 'delete':
                return registry.delete_entry(path=path, name=name)
            elif mode == 'list':
                return registry.list_key(path=path, max_output=max_output)
            else:
                return 'Error: mode must be "get", "set", "delete", or "list".'
        except Exception:
            raise
