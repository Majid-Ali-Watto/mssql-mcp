"""Against a real SQL Server. Set MSSQL_MCP_TEST_CONFIG to a config whose login is read-only, and optionally
MSSQL_MCP_TEST_WRITE_CONFIG (the same plus write_user, with dbo.people) and MSSQL_MCP_TEST_ADMIN_CONFIG to one
whose login can write (it must be refused)."""

import os
from dataclasses import replace
from pathlib import Path

import pymssql
import pytest

from mssql_mcp.config import load
from mssql_mcp.db import Database, DbError

pytestmark = pytest.mark.integration


def _db(var: str) -> Database:
    path = os.environ.get(var)
    if not path:
        pytest.skip(f"{var} is not set")
    return Database(load(Path(path).expanduser()))


@pytest.fixture
def db():
    return _db("MSSQL_MCP_TEST_CONFIG")


def test_catalog_and_query(db):
    name = db.config.databases[0]
    tables = db.list_tables(name)
    assert tables.columns == ["schema", "name", "type", "approx_rows"]
    assert tables.rows, "the first database has no tables"
    schema, table = tables.rows[0][0], tables.rows[0][1]
    cols = db.describe_table(name, f"{schema}.{table}")
    assert cols.columns[:2] == ["name", "type"] and cols.rows
    r = db.read_query(name, "SELECT n FROM (VALUES (1), (2), (3)) AS t(n)", max_rows=2)
    assert r.rows == [[1], [2]] and r.truncated


def test_percent_signs_in_a_query_stay_as_they_are(db):
    sql = "SELECT '%s %d', CASE WHEN 'blacksmith' LIKE '%smith%' THEN 1 ELSE 0 END"
    assert db.read_query(db.config.databases[0], sql).rows == [["%s %d", 1]]


def test_writes_are_refused_by_the_server(db):
    name = db.config.databases[0]
    schema, table = db.list_tables(name).rows[0][:2]
    with pytest.raises(DbError, match="permission"):
        db.read_query(name, f"DELETE FROM [{schema}].[{table}] WHERE 1 = 0")
    with pytest.raises(DbError, match="permission"):
        db.read_query(name, "CREATE TABLE mssql_mcp_probe (i int)")


def test_sql_errors_are_reported(db):
    with pytest.raises(DbError, match="no_such_table"):
        db.read_query(db.config.databases[0], "SELECT * FROM no_such_table")


def test_a_timeout_is_reported_as_one(db):
    fast = Database(replace(db.config, query_timeout=1))
    with pytest.raises(DbError, match=r"timed out"):
        fast.read_query(db.config.databases[0], "WAITFOR DELAY '00:00:05'; SELECT 1")


def test_missing_table_is_an_error(db):
    with pytest.raises(DbError, match="call list_tables"):
        db.describe_table(db.config.databases[0], "no_such_table")


def test_login_that_can_write_to_another_database_is_refused(db):
    """read_query could otherwise run `INSERT other.dbo.t ...; COMMIT`."""
    admin = _db("MSSQL_MCP_TEST_ADMIN_CONFIG").config
    conn = pymssql.connect(admin.host, admin.user, admin.password, port=str(admin.port), autocommit=True)
    cur = conn.cursor()
    try:
        cur.execute("CREATE DATABASE mssql_mcp_other")
        cur.execute(f"USE mssql_mcp_other; CREATE USER [{db.config.user}] FOR LOGIN [{db.config.user}]")
        cur.execute(f"ALTER ROLE db_datareader ADD MEMBER [{db.config.user}]")
        assert db.read_query(db.config.databases[0], "SELECT 1").rows == [[1]]
        cur.execute(f"ALTER ROLE db_datawriter ADD MEMBER [{db.config.user}]")
        with pytest.raises(DbError, match="mssql_mcp_other"):
            Database(db.config).read_query(db.config.databases[0], "SELECT 1")
    finally:
        cur.execute("USE master; DROP DATABASE IF EXISTS mssql_mcp_other")
        conn.close()


def test_row_changes():
    db = _db("MSSQL_MCP_TEST_WRITE_CONFIG")
    name = db.config.databases[0]

    def names():
        return db.read_query(name, "SELECT name FROM dbo.people WHERE id >= 100 ORDER BY id").rows

    try:
        assert db.insert_row(name, "dbo.people", {"id": 100, "name": "100% O'Neil"}) == 1
        assert db.insert_row(name, "people", {"id": 101, "name": "x"}) == 1
        assert names() == [["100% O'Neil"], ["x"]]
        assert db.update_rows(name, "dbo.people", {"name": "y"}, {"id": 101}) == 1
        assert names() == [["100% O'Neil"], ["y"]]
        with pytest.raises(DbError, match="unknown column"):
            db.delete_rows(name, "dbo.people", {"id = id --": 1})
        with pytest.raises(DbError, match="where is empty"):
            db.delete_rows(name, "dbo.people", {})
    finally:
        for i in (100, 101):
            db.delete_rows(name, "dbo.people", {"id": i})
    assert names() == []


def test_row_changes_with_odd_names_and_a_trigger_that_returns_no_rows():
    db = _db("MSSQL_MCP_TEST_WRITE_CONFIG")
    name, table = db.config.databases[0], "dbo.row odd %s]name"
    try:
        assert db.insert_row(name, table, {"id": 1, "50% [x]": "a%s", "%d": None}) == 1
        assert db.update_rows(name, table, {"%d": "b"}, {"%d": None, "50% [x]": "a%s", "id": 1}) == 1
        assert db.read_query(name, "SELECT * FROM dbo.[row odd %s]]name]").rows == [[1, "a%s", "b"]]
    finally:
        assert db.delete_rows(name, table, {"id": 1}) == 1


def test_row_cap_rolls_back():
    db = _db("MSSQL_MCP_TEST_WRITE_CONFIG")
    name = db.config.databases[0]
    capped = Database(replace(db.config, max_write_rows=1))
    try:
        for i in (200, 201):
            db.insert_row(name, "dbo.people", {"id": i, "name": "cap"})
        with pytest.raises(DbError, match="2 rows would change"):
            capped.delete_rows(name, "dbo.people", {"name": "cap"})
        assert db.read_query(name, "SELECT COUNT(*) FROM dbo.people WHERE name = 'cap'").rows == [[2]]
    finally:
        for i in (200, 201):
            db.delete_rows(name, "dbo.people", {"id": i})


def test_overpowered_write_login_is_refused():
    admin = _db("MSSQL_MCP_TEST_ADMIN_CONFIG")
    config = replace(admin.config, write_user=admin.config.user, write_password=admin.config.password)
    with pytest.raises(DbError, match="use a write login"):
        Database(config).delete_rows(config.databases[0], "dbo.people", {"id": -1})


def test_writable_login_is_refused():
    admin = _db("MSSQL_MCP_TEST_ADMIN_CONFIG")
    with pytest.raises(DbError, match="read-only login"):
        admin.read_query(admin.config.databases[0], "SELECT 1")
