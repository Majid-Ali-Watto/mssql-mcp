import os
from pathlib import Path

import pytest

from mssql_mcp.config import ConfigError, load, parse

BASE = {"host": "localhost", "user": "reader", "password": "pw", "databases": ["a", "b"]}


def test_defaults():
    c = parse(BASE)
    assert (c.port, c.max_rows, c.max_result_bytes, c.query_timeout, c.databases) == (
        1433,
        200,
        100_000,
        30,
        ("a", "b"),
    )


def test_password_from_env():
    raw = {k: v for k, v in BASE.items() if k != "password"} | {"password_env": "PW"}
    assert parse(raw, env={"PW": "secret"}).password == "secret"
    with pytest.raises(ConfigError, match="PW"):
        parse(raw, env={})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"password_env": "X"}, "exactly one"),
        ({"databases": []}, "databases"),
        ({"databases": ["a", "a"]}, "duplicates"),
        ({"port": 0}, "port"),
        ({"max_rows": True}, "max_rows"),
        ({"max_result_bytes": 999}, "max_result_bytes"),
        ({"max_result_bytes": 10_000_001}, "max_result_bytes"),
        ({"host": " "}, "host"),
        ({"hots": "x"}, "unknown keys: hots"),
    ],
)
def test_invalid(change, message):
    with pytest.raises(ConfigError, match=message):
        parse(BASE | change, env={"X": "1"})


def test_load_errors_and_permission_warning(tmp_path: Path, capsys):
    with pytest.raises(ConfigError, match="cannot read"):
        load(tmp_path / "missing.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("host = ")
    with pytest.raises(ConfigError, match="invalid TOML"):
        load(bad)
    good = tmp_path / "c.toml"
    good.write_text('host = "h"\nuser = "u"\npassword = "p"\ndatabases = ["d"]\n')
    os.chmod(good, 0o644)
    load(good)
    assert "chmod 600" in capsys.readouterr().err
    os.chmod(good, 0o600)
    load(good)
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("host", "raw", "expected"),
    [
        ("db.example", {}, "require"),
        ("localhost", {}, "request"),
        ("LOCALHOST\\SQLEXPRESS", {}, "request"),
        ("localhost.example", {}, "require"),
        ("db.example", {"encryption": "off"}, "off"),
    ],
)
def test_connections_off_this_machine_are_encrypted(host, raw, expected):
    assert parse(BASE | {"host": host} | raw).encryption == expected


def test_invalid_encryption_and_query_log():
    with pytest.raises(ConfigError, match="'encryption' must be one of"):
        parse(BASE | {"encryption": "yes"})
    with pytest.raises(ConfigError, match="'query_log' must be true or false"):
        parse(BASE | {"query_log": "no"})
