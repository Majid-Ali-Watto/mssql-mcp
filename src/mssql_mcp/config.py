"""Loads and checks the TOML config file."""

from __future__ import annotations

import os
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path.home() / ".config" / "mssql-mcp" / "config.toml"


class ConfigError(Exception):
    """The config file is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    user: str
    password: str
    databases: tuple[str, ...]
    max_rows: int = 200
    max_cell_chars: int = 2000
    max_result_bytes: int = 100_000
    query_timeout: int = 30
    login_timeout: int = 10


def _int(raw: dict, key: str, default: int, low: int, high: int) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ConfigError(f"'{key}' must be an integer from {low} to {high}")
    return value


def _str(raw: dict, key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"'{key}' is required and must be a non-empty string")
    return value


def parse(raw: dict, env: dict[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    known = {
        "host", "port", "user", "password", "password_env", "databases",
        "max_rows", "max_cell_chars", "max_result_bytes", "query_timeout", "login_timeout",
    }  # fmt: skip
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ConfigError(f"unknown keys: {', '.join(unknown)}")

    if ("password" in raw) == ("password_env" in raw):
        raise ConfigError("set exactly one of 'password' or 'password_env'")
    if "password_env" in raw:
        name = _str(raw, "password_env")
        if name not in env:
            raise ConfigError(f"environment variable {name} (password_env) is not set")
        password = env[name]
    else:
        password = _str(raw, "password")

    databases = raw.get("databases")
    if not isinstance(databases, list) or not databases or not all(isinstance(d, str) and d.strip() for d in databases):
        raise ConfigError("'databases' must be a non-empty list of database names")
    if len(set(databases)) != len(databases):
        raise ConfigError("'databases' has duplicates")

    return Config(
        host=_str(raw, "host"),
        port=_int(raw, "port", 1433, 1, 65535),
        user=_str(raw, "user"),
        password=password,
        databases=tuple(databases),
        max_rows=_int(raw, "max_rows", 200, 1, 10_000),
        max_cell_chars=_int(raw, "max_cell_chars", 2000, 20, 1_000_000),
        max_result_bytes=_int(raw, "max_result_bytes", 100_000, 1_000, 10_000_000),
        query_timeout=_int(raw, "query_timeout", 30, 1, 3600),
        login_timeout=_int(raw, "login_timeout", 10, 1, 300),
    )


def load(path: Path) -> Config:
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ConfigError(f"cannot read config {path}: {e.strerror}") from e
    try:
        raw = tomllib.loads(data.decode())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"invalid TOML in {path}: {e}") from e
    if "password" in raw and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"warning: {path} holds a password and is readable by others; run chmod 600 on it", file=sys.stderr)
    return parse(raw)
