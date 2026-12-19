"""SQL Server access: read-only check, catalog queries and guarded query execution.

Read-only is enforced by SQL Server, not by inspecting the SQL text:
1. Before a database is first queried, `check_read_only` asks the server which permissions the login has there
   and refuses the database if any of them can change data or schema.
2. Every query runs inside a transaction that is always rolled back.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import threading
import uuid
from dataclasses import dataclass
from typing import Any

import pymssql

from .config import Config

# Database- and object-level permissions a read-only login may hold. Anything else (INSERT, UPDATE, DELETE,
# EXECUTE, ALTER, CREATE ..., CONTROL, TAKE OWNERSHIP, IMPERSONATE, ...) makes the database refused.
READ_PERMISSIONS = frozenset({"CONNECT", "SELECT", "SHOWPLAN", "REFERENCES"})


class DbError(Exception):
    """A user-facing error: shown to the MCP client as the tool's error text."""


def is_read_permission(name: str) -> bool:
    return name in READ_PERMISSIONS or name.startswith("VIEW ")


def write_permissions(names: set[str]) -> list[str]:
    return sorted(n for n in names if not is_read_permission(n))


def to_json(value: Any, max_chars: int) -> Any:
    """Convert a value from pymssql into something JSON can carry without loss or surprises."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if -(2**53) <= value <= 2**53 else str(value)  # JavaScript clients lose precision past 2^53
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<BLOB: {len(value)} bytes>"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    text = str(value)
    if len(text) > max_chars:
        return f"{text[:max_chars]}… ({len(text)} chars)"
    return text


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    # Why rows were left out: "max_rows" (row limit) or "max_result_bytes" (size budget). None if nothing was left out.
    stopped_by: str | None = None


def within_budget(columns: list[str], rows: list[list[Any]], budget: int) -> tuple[list[list[Any]], bool]:
    """Keep rows, in order, while their JSON size (with the column names) stays within `budget` bytes.

    The first row is always kept so the caller gets at least one row. Returns (kept rows, whether any were dropped).
    """
    used = _json_size(columns)
    kept: list[list[Any]] = []
    for row in rows:
        size = _json_size(row) + 1  # the comma between rows
        if kept and used + size > budget:
            return kept, True
        kept.append(row)
        used += size
    return kept, False


def _json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


class Database:
    """One configured server; each call opens its own short-lived connection."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._verified: set[str] = set()
        self._lock = threading.Lock()

    def _connect(self, database: str) -> pymssql.Connection:
        if database not in self.config.databases:
            raise DbError(f"unknown database '{database}'; available: {', '.join(self.config.databases)}")
        try:
            return pymssql.connect(
                server=self.config.host,
                port=str(self.config.port),
                user=self.config.user,
                password=self.config.password,
                database=database,
                login_timeout=self.config.login_timeout,
                timeout=self.config.query_timeout,
                autocommit=False,
                appname="mssql-mcp",
            )
        except pymssql.Error as e:
            raise DbError(
                f"cannot connect to {database} on {self.config.host}:{self.config.port}: {_message(e)}"
            ) from e

    def check_read_only(self, conn: pymssql.Connection, database: str) -> None:
        cur = conn.cursor()
        cur.execute("SELECT IS_SRVROLEMEMBER('sysadmin'), HAS_PERMS_BY_NAME(NULL, NULL, 'CONTROL SERVER')")
        sysadmin, control_server = cur.fetchone()
        if sysadmin == 1 or control_server == 1:
            raise DbError(f"login '{self.config.user}' is a server administrator; use a read-only login")
        cur.execute("SELECT permission_name FROM fn_my_permissions(NULL, 'DATABASE')")
        names = {row[0] for row in cur.fetchall()}
        # Grants on single objects or schemas to the login's user or any role it belongs to.
        cur.execute(
            """
            SELECT DISTINCT p.permission_name
            FROM sys.database_permissions AS p
            JOIN sys.database_principals AS dp ON dp.principal_id = p.grantee_principal_id
            WHERE p.class <> 0 AND p.state IN ('G', 'W')
              AND (dp.principal_id = DATABASE_PRINCIPAL_ID() OR (dp.type = 'R' AND IS_ROLEMEMBER(dp.name) = 1))
            """
        )
        names |= {row[0] for row in cur.fetchall()}
        bad = write_permissions(names)
        if bad:
            raise DbError(
                f"login '{self.config.user}' can change data in '{database}' ({', '.join(bad)}); "
                "mssql-mcp only works with a read-only login (e.g. db_datareader only)"
            )

    def _run(self, database: str, sql: str, params: tuple = (), max_rows: int | None = None) -> QueryResult:
        limit = max_rows or self.config.max_rows
        conn = self._connect(database)
        try:
            with self._lock:
                verified = database in self._verified
            if not verified:
                self.check_read_only(conn, database)
                with self._lock:
                    self._verified.add(database)
            cur = conn.cursor()
            try:
                cur.execute(sql, params or None)
                while cur.description is None and cur.nextset():
                    pass
                if cur.description is None:
                    return QueryResult(columns=[], rows=[], truncated=False)
                columns = [c[0] or f"column{i + 1}" for i, c in enumerate(cur.description)]
                fetched = cur.fetchmany(limit + 1)
            except pymssql.Error as e:
                raise DbError(_message(e)) from e
            rows = [[to_json(v, self.config.max_cell_chars) for v in row] for row in fetched[:limit]]
            rows, over_budget = within_budget(columns, rows, self.config.max_result_bytes)
            if over_budget:
                return QueryResult(columns, rows, truncated=True, stopped_by="max_result_bytes")
            if len(fetched) > limit:
                return QueryResult(columns, rows, truncated=True, stopped_by="max_rows")
            return QueryResult(columns=columns, rows=rows, truncated=False)
        finally:
            try:
                conn.rollback()  # never commit anything
            finally:
                conn.close()

    def list_tables(self, database: str) -> QueryResult:
        return self._run(
            database,
            """
            SELECT s.name AS [schema], o.name AS name,
                   CASE o.type WHEN 'U' THEN 'table' ELSE 'view' END AS type,
                   (SELECT SUM(p.rows) FROM sys.partitions AS p
                     WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) AS approx_rows
            FROM sys.objects AS o JOIN sys.schemas AS s ON s.schema_id = o.schema_id
            WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0
            ORDER BY s.name, o.name
            """,
            max_rows=10_000,
        )

    def describe_table(self, database: str, table: str) -> QueryResult:
        schema, _, name = table.rpartition(".")
        return self._run(
            database,
            """
            SELECT c.COLUMN_NAME AS name,
                   c.DATA_TYPE + COALESCE('(' + CASE WHEN c.CHARACTER_MAXIMUM_LENGTH = -1 THEN 'max'
                       ELSE CAST(c.CHARACTER_MAXIMUM_LENGTH AS varchar(10)) END + ')', '') AS type,
                   c.IS_NULLABLE AS nullable, c.COLUMN_DEFAULT AS [default],
                   CASE WHEN k.COLUMN_NAME IS NULL THEN 'NO' ELSE 'YES' END AS primary_key
            FROM INFORMATION_SCHEMA.COLUMNS AS c
            LEFT JOIN (
                SELECT ku.TABLE_SCHEMA, ku.TABLE_NAME, ku.COLUMN_NAME
                FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS AS tc
                JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE AS ku
                  ON ku.CONSTRAINT_NAME = tc.CONSTRAINT_NAME AND ku.TABLE_SCHEMA = tc.TABLE_SCHEMA
                WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
            ) AS k ON k.TABLE_SCHEMA = c.TABLE_SCHEMA AND k.TABLE_NAME = c.TABLE_NAME AND k.COLUMN_NAME = c.COLUMN_NAME
            WHERE c.TABLE_SCHEMA = %s AND c.TABLE_NAME = %s
            ORDER BY c.ORDINAL_POSITION
            """,
            (schema or "dbo", name),
            max_rows=10_000,
        )

    def read_query(self, database: str, sql: str, max_rows: int | None = None) -> QueryResult:
        if not sql.strip():
            raise DbError("sql is empty")
        if max_rows is not None and not 1 <= max_rows <= self.config.max_rows:
            raise DbError(f"max_rows must be from 1 to {self.config.max_rows}")
        return self._run(database, sql, max_rows=max_rows)


def _message(e: pymssql.Error) -> str:
    """Server message text without pymssql's tuple/bytes wrapping."""
    args = e.args
    if len(args) >= 2 and isinstance(args[1], bytes):
        text = args[1].decode(errors="replace")
        return text.split("DB-Lib error message")[0].strip() or text.strip()
    return str(e)
