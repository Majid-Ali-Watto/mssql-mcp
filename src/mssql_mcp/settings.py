"""Which tools are allowed: a JSON file next to the config, read on every call so changes apply at once."""

from __future__ import annotations

import json
import os
from pathlib import Path

# name -> (allowed by default, what it does)
TOOLS: dict[str, tuple[bool, str]] = {
    "list_databases": (True, "List the configured databases"),
    "list_tables": (True, "List tables and views"),
    "describe_table": (True, "Show a table's columns"),
    "read_query": (True, "Run read-only T-SQL"),
    "insert_row": (False, "Add a row"),
    "update_rows": (False, "Edit rows"),
    "delete_rows": (False, "Delete rows"),
}


class SettingsError(Exception):
    """The settings file exists but cannot be used; nothing is allowed until it is fixed."""


def settings_path(config: Path) -> Path:
    return config.with_suffix(".settings.json")


def load(path: Path | None) -> dict[str, bool]:
    allowed = {name: default for name, (default, _) in TOOLS.items()}
    if path is None:
        return allowed
    try:
        saved = json.loads(path.read_text())["tools"]
        # only a real `true` allows a tool
        return allowed | {name: value is True for name, value in saved.items() if name in TOOLS}
    except FileNotFoundError:
        return allowed
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SettingsError(f"cannot read settings {path}: {e}; fix or delete it") from e


def save(path: Path, enabled: set[str]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"tools": {name: name in enabled for name in TOOLS}}, indent=2) + "\n")
    os.replace(tmp, path)  # a running server never sees a half-written file
