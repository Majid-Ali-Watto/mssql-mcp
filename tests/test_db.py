import datetime as dt
import decimal
import json
import uuid

import pymssql
import pytest

from mssql_mcp.config import parse
from mssql_mcp.db import (
    ROW_PERMISSIONS,
    Database,
    DbError,
    quote_name,
    to_json,
    within_budget,
    write_permissions,
)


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


def test_write_login_may_only_change_rows():
    held = {"SELECT", "INSERT", "UPDATE", "DELETE", "EXECUTE", "ALTER"}
    assert write_permissions(held, ROW_PERMISSIONS) == ["ALTER", "EXECUTE"]


def test_identifiers_are_quoted():
    assert quote_name("a]b%s") == "[a]]b%s]"
    with pytest.raises(DbError, match="looks like a query parameter"):
        quote_name("a%(p0)s")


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


def test_budget_stops_rows_and_reports_it(make_db):
    db, conn = make_db(["v"], [["x" * 300] for _ in range(10)], max_result_bytes=1000)
    r = db.read_query("a", "SELECT v FROM t")
    # column header (~5 bytes) plus rows of ~303 bytes each: three fit in 1000 bytes
    assert len(r.rows) == 3
    assert r.truncated and r.stopped_by == "max_result_bytes"
    assert len(json.dumps(r.rows)) <= 1000
    assert conn.rolled_back and conn.closed


def test_first_row_is_kept_even_over_budget(make_db):
    db, _ = make_db(["a", "b", "c"], [["y" * 1999, "y" * 1999, "y" * 1999] for _ in range(3)], max_result_bytes=1000)
    r = db.read_query("a", "SELECT * FROM t")
    assert len(r.rows) == 1
    assert r.truncated and r.stopped_by == "max_result_bytes"


def test_row_limit_is_reported_as_max_rows(make_db):
    db, _ = make_db(["n"], [[i] for i in range(5)], max_rows=2)
    r = db.read_query("a", "SELECT n FROM t")
    assert r.rows == [[0], [1]]
    assert r.truncated and r.stopped_by == "max_rows"


def test_small_result_is_not_truncated(make_db):
    db, _ = make_db(["n"], [[1], [2], [3]])
    r = db.read_query("a", "SELECT n FROM t")
    assert r.rows == [[1], [2], [3]]
    assert not r.truncated and r.stopped_by is None


def test_budget_counts_column_names(make_db):
    wide = [f"column_{i:04d}" for i in range(400)]  # ~5.6 KB of header alone
    db, _ = make_db(wide, [[1] * 400 for _ in range(3)], max_result_bytes=1000)
    r = db.read_query("a", "SELECT * FROM t")
    assert len(r.rows) == 1
    assert r.stopped_by == "max_result_bytes"


def test_within_budget_keeps_rows_in_order():
    rows = [["a" * 10], ["b" * 10], ["c" * 10]]
    kept, dropped = within_budget(["v"], rows, 10_000)
    assert kept == rows and not dropped
    kept, dropped = within_budget(["v"], rows, 30)
    assert kept == rows[:1] and dropped


def test_a_query_is_sent_without_parameters(make_db, monkeypatch):
    db, conn = make_db(["n"], [[1]])
    calls = []
    monkeypatch.setattr(type(conn.cursor()), "execute", lambda self, *args: calls.append(args))
    sql = "SELECT 1 WHERE 'smith' LIKE '%smi%'"
    db.read_query("a", sql)
    assert calls == [(sql,)]  # pymssql would put even a None in place of the %s


def test_a_failed_rollback_does_not_hide_the_query_error(make_db, monkeypatch):
    db, conn = make_db(["n"], [])

    def dead(*args):
        raise RuntimeError("Not connected to any MS SQL server")

    def timeout(*args):
        raise pymssql.OperationalError(20003, b"Adaptive Server connection timed out")

    monkeypatch.setattr(conn, "rollback", dead)
    monkeypatch.setattr(type(conn.cursor()), "execute", timeout)
    with pytest.raises(DbError, match="timed out"):
        db.read_query("a", "SELECT 1")
    assert conn.closed
