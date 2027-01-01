"""SQL Server access: read-only check, catalog queries and guarded query execution.

Writes (`insert_row`, `update_rows`, `delete_rows`) use a second login and never run SQL from the client.
Read-only is enforced by SQL Server, not by inspecting the SQL text:
1. Before a database is first queried, `check_read_only` asks the server which permissions the login has there
   and refuses the database if any of them can change data or schema. The other databases on the server that the
   login can reach are checked too: SQL can name them (`other.dbo.t`) and commit its own transaction.
2. Every query runs inside a transaction that is always rolled back.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pymssql

from .config import Config

# Database- and object-level permissions a read-only login may hold. Anything else (INSERT, UPDATE, DELETE,
# EXECUTE, ALTER, CREATE ..., CONTROL, TAKE OWNERSHIP, IMPERSONATE, ...) makes the database refused.
READ_PERMISSIONS = frozenset({"CONNECT", "SELECT", "SHOWPLAN", "REFERENCES"})


# What the current user may do: on the database, then grants on single objects or schemas to the user or its roles.
PERMISSIONS_SQL = """
SELECT permission_name COLLATE DATABASE_DEFAULT FROM fn_my_permissions(NULL, 'DATABASE')
UNION
SELECT p.permission_name COLLATE DATABASE_DEFAULT
FROM sys.database_permissions AS p
JOIN sys.database_principals AS dp ON dp.principal_id = p.grantee_principal_id
WHERE p.class <> 0 AND p.state IN ('G', 'W')
  AND (dp.principal_id = DATABASE_PRINCIPAL_ID() OR (dp.type = 'R' AND IS_ROLEMEMBER(dp.name) = 1))
"""


class DbError(Exception):
    """A user-facing error: shown to the MCP client as the tool's error text."""


def is_read_permission(name: str) -> bool:
    return name in READ_PERMISSIONS or name.startswith("VIEW ")


# The only extra permissions the write login may hold.
ROW_PERMISSIONS = frozenset({"INSERT", "UPDATE", "DELETE"})


def write_permissions(names: set[str], allowed: frozenset[str] = frozenset()) -> list[str]:
    return sorted(n for n in names if not is_read_permission(n) and n not in allowed)


def quote_name(name: str) -> str:
    """Bracket-quote an identifier for a statement whose parameters are `%(p0)s`: any other `%` stays as it is."""
    if "%(" in name:
        raise DbError(f"cannot change '{name}': its name looks like a query parameter")
    return "[" + name.replace("]", "]]") + "]"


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
        self._write_verified: set[str] = set()
        self._lock = threading.Lock()

    def _connect(self, database: str, write: bool = False) -> pymssql.Connection:
        if database not in self.config.databases:
            raise DbError(f"unknown database '{database}'; available: {', '.join(self.config.databases)}")
        try:
            return pymssql.connect(
                server=self.config.host,
                port=str(self.config.port),
                user=self.config.write_user if write else self.config.user,
                password=self.config.write_password if write else self.config.password,
                database=database,
                login_timeout=self.config.login_timeout,
                timeout=self.config.query_timeout,
                autocommit=False,
                appname="mssql-mcp",
                encryption=self.config.encryption,
            )
        except pymssql.Error as e:
            raise DbError(
                f"cannot connect to {database} on {self.config.host}:{self.config.port}: {_message(e)}"
            ) from e

    def check_permissions(self, conn: pymssql.Connection, database: str, write: bool = False) -> None:
        """Refuse a read login that can change anything, or a write login that can do more than change rows."""
        user = self.config.write_user if write else self.config.user
        kind = "write" if write else "read-only"
        cur = conn.cursor()
        cur.execute("SELECT IS_SRVROLEMEMBER('sysadmin'), HAS_PERMS_BY_NAME(NULL, NULL, 'CONTROL SERVER')")
        sysadmin, control_server = cur.fetchone()
        if sysadmin == 1 or control_server == 1:
            raise DbError(f"login '{user}' is a server administrator; use a {kind} login")
        cur.execute(PERMISSIONS_SQL)
        bad = write_permissions({row[0] for row in cur.fetchall()}, ROW_PERMISSIONS if write else frozenset())
        if bad and write:
            raise DbError(
                f"write login '{user}' can do more than change rows in '{database}' ({', '.join(bad)}); "
                "give it only db_datareader and db_datawriter"
            )
        if bad:
            raise DbError(
                f"login '{user}' can change data in '{database}' ({', '.join(bad)}); "
                "mssql-mcp only reads with a read-only login (e.g. db_datareader only)"
            )
        if write:
            return  # the write login never runs the client's SQL
        cur.execute(
            "SELECT name FROM sys.databases WHERE database_id > 4 AND name <> DB_NAME() AND HAS_DBACCESS(name) = 1"
        )
        for other in [row[0] for row in cur.fetchall()]:
            cur.execute(f"EXEC [{other.replace(']', ']]')}].sys.sp_executesql N'{PERMISSIONS_SQL.replace("'", "''")}'")
            if bad := write_permissions({row[0] for row in cur.fetchall()}):
                raise DbError(
                    f"login '{user}' can change data in '{other}' on the same server ({', '.join(bad)}), which a "
                    f"query on '{database}' could reach; use a login that is read-only everywhere"
                )

    def _verify(self, conn: pymssql.Connection, database: str, write: bool = False) -> None:
        """Check the login's permissions the first time a database is used."""
        verified = self._write_verified if write else self._verified
        with self._lock:
            if database in verified:
                return
        try:
            self.check_permissions(conn, database, write)
        except pymssql.Error as e:
            raise DbError(f"cannot check the login's permissions in {database}: {_message(e)}") from e
        with self._lock:
            verified.add(database)

    def _run(self, database: str, sql: str, params: tuple = (), max_rows: int | None = None) -> QueryResult:
        limit = max_rows or self.config.max_rows
        conn = self._connect(database)
        try:
            self._verify(conn, database)
            cur = conn.cursor()
            try:
                # No params argument at all without parameters: given None, pymssql replaces a %s or %d in the
                # client's SQL (LIKE '%smith%') with NULL.
                cur.execute(sql, *([params] if params else []))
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
            _rollback_and_close(conn)  # never commit anything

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
        schema = schema or "dbo"
        result = self._run(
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
            (schema, name),
            max_rows=10_000,
        )
        if not result.rows:
            raise DbError(f"no table or view '{schema}.{name}' in '{database}'; call list_tables for the names")
        return result

    def read_query(self, database: str, sql: str, max_rows: int | None = None) -> QueryResult:
        if not sql.strip():
            raise DbError("sql is empty")
        if max_rows is not None and not 1 <= max_rows <= self.config.max_rows:
            raise DbError(f"max_rows must be from 1 to {self.config.max_rows}")
        return self._run(database, sql, max_rows=max_rows)

    def insert_row(self, database: str, table: str, values: dict[str, Any]) -> int:
        def statement(target: str, column: Callable[[str], str]) -> tuple[str, list[Any]]:
            names = ", ".join(column(c) for c in values)
            return f"INSERT INTO {target} ({names}) VALUES ({_marks(len(values))})", list(values.values())

        if not values:
            raise DbError("values is empty")
        return self._write(database, table, statement)

    def update_rows(self, database: str, table: str, values: dict[str, Any], where: dict[str, Any]) -> int:
        def statement(target: str, column: Callable[[str], str]) -> tuple[str, list[Any]]:
            assignments = ", ".join(f"{column(c)} = %(p{i})s" for i, c in enumerate(values))
            condition, params = _where(where, column, len(values))
            return f"UPDATE {target} SET {assignments} WHERE {condition}", [*values.values(), *params]

        if not values:
            raise DbError("values is empty")
        return self._write(database, table, statement)

    def delete_rows(self, database: str, table: str, where: dict[str, Any]) -> int:
        def statement(target: str, column: Callable[[str], str]) -> tuple[str, list[Any]]:
            condition, params = _where(where, column)
            return f"DELETE FROM {target} WHERE {condition}", params

        return self._write(database, table, statement)

    def _write(self, database: str, table: str, statement: Callable) -> int:
        """Run one row change as the write login; commit only if it stays within `max_write_rows`."""
        if not self.config.write_user:
            raise DbError("no write login: set write_user and write_password_env in the config, then restart")
        schema, _, name = table.rpartition(".")
        schema = schema or "dbo"
        conn = self._connect(database, write=True)
        try:
            self._verify(conn, database, write=True)
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
                    (schema, name),
                )
                columns = {row[0] for row in cur.fetchall()}
                if not columns:
                    raise DbError(f"no table '{schema}.{name}' in '{database}'")

                def column(c: str) -> str:
                    if c not in columns:
                        raise DbError(f"unknown column '{c}'; available: {', '.join(sorted(columns))}")
                    return quote_name(c)

                sql, params = statement(f"{quote_name(schema)}.{quote_name(name)}", column)
                cur.execute(f"{sql}; SELECT @@ROWCOUNT", {f"p{i}": v for i, v in enumerate(params)})
                rows = []
                while True:  # the count is the last result set; triggers may return others before it, also empty ones
                    if cur.description is not None:
                        rows = cur.fetchall()
                    if not cur.nextset():
                        break
                count = rows[-1][0]
            except pymssql.Error as e:
                raise DbError(_message(e)) from e
            if count > self.config.max_write_rows:
                raise DbError(
                    f"{count} rows would change, more than max_write_rows ({self.config.max_write_rows}); "
                    "nothing was changed. Narrow 'where'."
                )
            try:
                conn.commit()
            except pymssql.Error as e:
                raise DbError(_message(e)) from e
            return count
        finally:
            _rollback_and_close(conn)  # no-op after a commit


def _rollback_and_close(conn: pymssql.Connection) -> None:
    try:
        conn.rollback()
    except Exception:  # a query timeout already dropped the connection (so the server rolled back): keep that error
        pass
    finally:
        conn.close()


def _marks(count: int) -> str:
    return ", ".join(f"%(p{i})s" for i in range(count))


def _where(where: dict[str, Any], column: Callable[[str], str], first: int = 0) -> tuple[str, list[Any]]:
    """Equality conditions joined with AND; None matches NULL. An empty filter is refused. `first`: the number of
    the first parameter."""
    if not where:
        raise DbError("where is empty: name at least one column so the whole table is never changed by accident")
    params = [v for v in where.values() if v is not None]
    marks = iter(range(first, first + len(params)))
    parts = [f"{column(c)} IS NULL" if v is None else f"{column(c)} = %(p{next(marks)})s" for c, v in where.items()]
    return " AND ".join(parts), params


def _message(e: pymssql.Error) -> str:
    """Server message text without pymssql's tuple/bytes wrapping."""
    args = e.args
    if len(args) >= 2 and isinstance(args[1], bytes):
        text = args[1].decode(errors="replace")
        return text.split("DB-Lib error message")[0].strip() or text.strip()
    return str(e)
