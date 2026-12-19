import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mssql_mcp.config import parse
from mssql_mcp.db import Database
from mssql_mcp.server import build


@pytest.fixture
def server():
    return build(Database(parse({"host": "h", "user": "u", "password": "p", "databases": ["a", "b"]})))


def test_tools_are_read_only(server):
    tools = anyio.run(server.list_tools)
    assert sorted(t.name for t in tools) == ["describe_table", "list_databases", "list_tables", "read_query"]
    assert all(t.annotations.read_only_hint and not t.annotations.open_world_hint for t in tools)


def test_list_databases(server):
    async def call():
        return await server.call_tool("list_databases", {})

    assert "a" in str(anyio.run(call))


def test_db_error_becomes_tool_error(server):
    async def call():
        return await server.call_tool("read_query", {"database": "zzz", "sql": "SELECT 1"})

    with pytest.raises(ToolError, match="unknown database 'zzz'"):
        anyio.run(call)
