"""`mssql-mcp setup`: ask a few questions, write the config, test it and add the server to Claude Code."""

from __future__ import annotations

import getpass
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from .config import ConfigError, load, parse
from .db import Database, DbError

REPO_URL = "git+https://github.com/Majid-Ali-Watto/mssql-mcp"
LOGIN_SQL = """\
-- Run as an administrator to create the read-only login (repeat from USE for each database):
CREATE LOGIN {user} WITH PASSWORD = '<the password>', CHECK_POLICY = ON;
GO
USE [{database}];
CREATE USER {user} FOR LOGIN {user};
ALTER ROLE db_datareader ADD MEMBER {user};
GO"""


def _ask(question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    return input(f"{question}{suffix}: ").strip() or default


def write_config(path: Path) -> None:
    host = _ask("SQL Server host", "localhost")
    port = _ask("Port", "1433")
    databases = [d.strip() for d in _ask("Databases (comma-separated)").split(",") if d.strip()]
    user = _ask("Read-only login", "claude_ro")
    raw = {
        "host": host,
        "port": int(port) if port.isdigit() else port,
        "user": user,
        "password": getpass.getpass("Password: "),
        "databases": databases,
    }
    parse(raw)  # refuse bad answers before anything is written
    path.parent.mkdir(parents=True, exist_ok=True)
    # JSON strings, numbers and lists are valid TOML values
    text = "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in raw.items())
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)


def server_command(path: Path) -> list[str]:
    root = Path(__file__).resolve().parents[2]
    run = ["uv", "run", "--directory", str(root), "mssql-mcp"]
    if not (root / "pyproject.toml").exists():  # installed, not a clone
        run = ["uvx", "--from", REPO_URL, "mssql-mcp"]
    return [*run, "--config", str(path)]


def run(path: Path) -> int:
    path = path.resolve()
    try:
        if path.exists():
            print(f"Using the existing config {path}")
        else:
            write_config(path)
            print(f"Saved {path}")
        config = load(path)
    except ConfigError as e:
        print(f"mssql-mcp: {e}")
        return 2
    except (EOFError, KeyboardInterrupt):
        print("\nSetup cancelled.")
        return 1

    db = Database(config)
    try:
        for database in config.databases:
            db.list_tables(database)
            print(f"Connected to {database} (read-only)")
    except DbError as e:
        print(f"{e}\n\n{LOGIN_SQL.format(user=config.user, database=config.databases[0])}")
        print(f"\nFix the login, or delete {path} to answer again, then rerun setup.")
        return 1

    command = ["claude", "mcp", "add", "--scope", "user", "mssql", "--", *server_command(path)]
    if shutil.which("claude") and _ask("Add to Claude Code? (y/n)", "y").lower() == "y":
        if subprocess.run(command).returncode == 0:
            print("Done. Restart Claude Code and ask it to list the databases.")
            return 0
        return 1
    print(f"Add this server to your MCP client:\n  {shlex.join(server_command(path))}")
    return 0
