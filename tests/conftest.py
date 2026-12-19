"""Shared fixtures: a Database whose connection is a fake cursor over fixed rows (no SQL Server)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from mssql_mcp.config import parse
from mssql_mcp.db import Database


class FakeCursor:
    def __init__(self, columns: list[str], rows: list[list[Any]]) -> None:
        self.description = [(name, None, None, None, None, None, None) for name in columns]
        self._rows = rows
        self._pos = 0

    def execute(self, sql: str, params: Any = None) -> None:
        pass

    def nextset(self) -> bool:
        return False

    def fetchmany(self, size: int) -> list[list[Any]]:
        out = self._rows[self._pos : self._pos + size]
        self._pos += size
        return out


class FakeConnection:
    def __init__(self, columns: list[str], rows: list[list[Any]]) -> None:
        self.columns = columns
        self.rows = rows
        self.rolled_back = False
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.columns, self.rows)

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def make_db(monkeypatch) -> Callable[..., tuple[Database, FakeConnection]]:
    """make_db(columns, rows, **config) -> (Database, connection) where every query reads the given rows."""

    def make(columns: list[str], rows: list[list[Any]], **config: Any) -> tuple[Database, FakeConnection]:
        raw = {"host": "h", "user": "u", "password": "p", "databases": ["a"]} | config
        db = Database(parse(raw))
        conn = FakeConnection(columns, rows)
        monkeypatch.setattr(db, "_connect", lambda database: conn)
        db._verified.add("a")  # skip the permission check: the fake is not a real login
        return db, conn

    return make
