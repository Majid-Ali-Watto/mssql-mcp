"""Command line: `mssql-mcp [--config PATH]` serves MCP over stdio."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .config import DEFAULT_PATH, ConfigError, load
from .db import Database
from .server import build


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mssql-mcp", description="Read-only MCP server for SQL Server (stdio).")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("MSSQL_MCP_CONFIG", DEFAULT_PATH)),
        help=f"TOML config file (default: $MSSQL_MCP_CONFIG or {DEFAULT_PATH})",
    )
    parser.add_argument("--version", action="version", version=f"mssql-mcp {__version__}")
    args = parser.parse_args(argv)
    try:
        config = load(args.config.expanduser())
    except ConfigError as e:
        print(f"mssql-mcp: {e}", file=sys.stderr)
        return 2
    build(Database(config)).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
