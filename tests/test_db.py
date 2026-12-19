import datetime as dt
import decimal
import uuid

import pytest

from mssql_mcp.config import parse
from mssql_mcp.db import Database, DbError, to_json, write_permissions


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, True),
        (42, 42),
        (2**53 + 1, str(2**53 + 1)),
        (float("nan"), None),
        (float("inf"), None),
        (1.5, 1.5),
        (decimal.Decimal("12.50"), "12.50"),
        (b"\x00\x01", "<BLOB: 2 bytes>"),
        (dt.datetime(2026, 1, 2, 3, 4, 5), "2026-01-02T03:04:05"),
        (dt.date(2026, 1, 2), "2026-01-02"),
        (uuid.UUID(int=1), "00000000-0000-0000-0000-000000000001"),
        ("short", "short"),
    ],
)
def test_to_json(value, expected):
    assert to_json(value, 100) == expected


def test_long_text_is_cut():
    assert to_json("x" * 50, 20) == "x" * 20 + "… (50 chars)"


def test_write_permissions():
    reader = {"CONNECT", "SELECT", "SHOWPLAN", "REFERENCES", "VIEW DEFINITION", "VIEW DATABASE STATE"}
    assert write_permissions(reader) == []
    assert write_permissions(reader | {"INSERT", "EXECUTE", "ALTER", "CREATE TABLE"}) == [
        "ALTER",
        "CREATE TABLE",
        "EXECUTE",
        "INSERT",
    ]


def test_unknown_database_is_refused_before_connecting():
    db = Database(parse({"host": "h", "user": "u", "password": "p", "databases": ["a"]}))
    with pytest.raises(DbError, match="unknown database 'b'; available: a"):
        db.read_query("b", "SELECT 1")


def test_query_arguments_are_checked():
    db = Database(parse({"host": "h", "user": "u", "password": "p", "databases": ["a"], "max_rows": 10}))
    with pytest.raises(DbError, match="empty"):
        db.read_query("a", "  ")
    with pytest.raises(DbError, match="max_rows must be from 1 to 10"):
        db.read_query("a", "SELECT 1", max_rows=11)
