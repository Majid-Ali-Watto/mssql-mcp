"""Command line: `mssql-mcp [--config PATH]` serves MCP over stdio; `mssql-mcp settings` opens the settings page."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, setup, ui
from .config import DEFAULT_PATH, ConfigError, load
from .db import Database
from .query_log import QueryLog, log_path
from .server import build
from .settings import settings_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mssql-mcp", description="MCP server for SQL Server (stdio).")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["serve", "setup", "settings"],
        default="serve",
        help="setup: first-time config; settings: tools",
    )
    parser.add_argument("--port", type=int, default=0, help="settings page port (default: any free one)")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("MSSQL_MCP_CONFIG", DEFAULT_PATH)),
        help=f"TOML config file (default: $MSSQL_MCP_CONFIG or {DEFAULT_PATH})",
    )
    parser.add_argument("--version", action="version", version=f"mssql-mcp {__version__}")
    args = parser.parse_args(argv)
    path = args.config.expanduser()
    if args.command == "setup":
        return setup.run(path)
    try:
        config = load(path)
    except ConfigError as e:
        print(f"mssql-mcp: {e}", file=sys.stderr)
        return 2
    if args.command == "settings":
        ui.serve(config, settings_path(path), args.port)
    else:
        log = QueryLog(log_path(path)) if config.query_log else None
        build(Database(config), settings_path(path), log).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
