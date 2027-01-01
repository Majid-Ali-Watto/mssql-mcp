"""Loads and checks the TOML config file."""

from __future__ import annotations

import os
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path.home() / ".config" / "mssql-mcp" / "config.toml"
ENCRYPTION = ("require", "request", "off")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", ".", "(local)")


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
    write_user: str | None = None
    write_password: str | None = None
    max_write_rows: int = 100
    encryption: str = "require"
    query_log: bool = True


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


def _password(raw: dict, key: str, env: dict[str, str]) -> str:
    env_key = f"{key}_env"
    if (key in raw) == (env_key in raw):
        raise ConfigError(f"set exactly one of '{key}' or '{env_key}'")
    if key in raw:
        return _str(raw, key)
    name = _str(raw, env_key)
    if name not in env:
        raise ConfigError(f"environment variable {name} ({env_key}) is not set")
    return env[name]


def _encryption(raw: dict, host: str) -> str:
    """The password and the rows never cross a network in clear text, unless the config says so."""
    local = host.split("\\")[0].strip().lower() in LOCAL_HOSTS
    value = raw.get("encryption", "request" if local else "require")
    if value not in ENCRYPTION:
        raise ConfigError(f"'encryption' must be one of {', '.join(ENCRYPTION)}")
    return value


def parse(raw: dict, env: dict[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    known = {
        "host", "port", "user", "password", "password_env", "databases",
        "max_rows", "max_cell_chars", "max_result_bytes", "query_timeout", "login_timeout",
        "write_user", "write_password", "write_password_env", "max_write_rows",
        "encryption", "query_log",
    }  # fmt: skip
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ConfigError(f"unknown keys: {', '.join(unknown)}")

    password = _password(raw, "password", env)
    write_user = write_password = None
    if {"write_user", "write_password", "write_password_env"} & set(raw):
        write_user = _str(raw, "write_user")
        write_password = _password(raw, "write_password", env)

    databases = raw.get("databases")
    if not isinstance(databases, list) or not databases or not all(isinstance(d, str) and d.strip() for d in databases):
        raise ConfigError("'databases' must be a non-empty list of database names")
    if len(set(databases)) != len(databases):
        raise ConfigError("'databases' has duplicates")

    host = _str(raw, "host")
    query_log = raw.get("query_log", True)
    if not isinstance(query_log, bool):
        raise ConfigError("'query_log' must be true or false")

    return Config(
        host=host,
        port=_int(raw, "port", 1433, 1, 65535),
        user=_str(raw, "user"),
        password=password,
        databases=tuple(databases),
        max_rows=_int(raw, "max_rows", 200, 1, 10_000),
        max_cell_chars=_int(raw, "max_cell_chars", 2000, 20, 1_000_000),
        max_result_bytes=_int(raw, "max_result_bytes", 100_000, 1_000, 10_000_000),
        query_timeout=_int(raw, "query_timeout", 30, 1, 3600),
        login_timeout=_int(raw, "login_timeout", 10, 1, 300),
        write_user=write_user,
        write_password=write_password,
        max_write_rows=_int(raw, "max_write_rows", 100, 1, 10_000),
        encryption=_encryption(raw, host),
        query_log=query_log,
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
    if {"password", "write_password"} & set(raw) and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"warning: {path} holds a password and is readable by others; run chmod 600 on it", file=sys.stderr)
    return parse(raw)
