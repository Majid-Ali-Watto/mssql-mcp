"""Against a real SQL Server. Set MSSQL_MCP_TEST_CONFIG to a config whose login is read-only, and optionally
MSSQL_MCP_TEST_ADMIN_CONFIG to one whose login can write (it must be refused)."""

import os
from pathlib import Path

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


def test_writable_login_is_refused():
    admin = _db("MSSQL_MCP_TEST_ADMIN_CONFIG")
    with pytest.raises(DbError, match="read-only login"):
        admin.read_query(admin.config.databases[0], "SELECT 1")
