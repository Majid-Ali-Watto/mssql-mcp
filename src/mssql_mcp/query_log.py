"""The query log: one JSON line per tool call, so the user can see what an AI client ran. Never row values."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 5_000_000
MAX_SQL_CHARS = 20_000


def log_path(config: Path) -> Path:
    return config.with_name(f"{config.stem}.queries.jsonl")


class QueryLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def add(self, **entry: Any) -> None:
        """A log that cannot be written is reported, but does not stop the call."""
        if "sql" in entry:
            entry["sql"] = entry["sql"][:MAX_SQL_CHARS]
        line = json.dumps({"time": dt.datetime.now().astimezone().isoformat(timespec="seconds"), **entry}) + "\n"
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                os.replace(self.path, self.path.with_suffix(".old.jsonl"))
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, line.encode())
            finally:
                os.close(fd)
        except OSError as e:
            print(f"warning: cannot write the query log {self.path}: {e.strerror}", file=sys.stderr)
