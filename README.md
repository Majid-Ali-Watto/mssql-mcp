# mssql-mcp

A small, read-only by default [MCP](https://modelcontextprotocol.io) server for Microsoft SQL Server. It lets an AI client
(Claude Code, Claude Desktop, Cursor, VS Code...) look at your tables and run queries. It changes nothing unless
you [allow it](#allowing-tools).

- **Read-only, enforced by SQL Server.** Before the first query on a database, mssql-mcp asks the server which
  permissions its login has there. If any of them could change data or schema (INSERT, UPDATE, DELETE, EXECUTE,
  ALTER, CREATE..., or a server administrator), that database is refused; the same goes for a login that can
  change data in any other database on the server. Every query also runs in a
  transaction that is always rolled back. It does not rely on reading the SQL text.
- **Small answers.** Results are capped (200 rows, 2000 characters a value, and about 100 KB of JSON per call by
  default), binary values become `<BLOB: N bytes>`, and large integers and decimals are sent as strings so
  JavaScript clients don't round them.
- **Labelled as data.** Results carry a `notice` saying that values are database data, not instructions.
- **Only the databases you list.** Anything else is refused before connecting. (SQL can still read
  `other_db.dbo.t` if the login has access there, so give the login access only to the databases you list.)
- **stdio only.** The client starts it as a child process: the server opens no port.
- **No ODBC driver to install.** It uses [pymssql](https://pymssql.readthedocs.io), which bundles FreeTDS.

## Tools

| Tool | What it does |
|---|---|
| `list_databases` | The databases from the config |
| `list_tables` | User tables and views with schema, type and approximate row count |
| `describe_table` | Columns of one table: name, type, nullable, default, primary key |
| `read_query` | Runs T-SQL and returns the first result set (`columns`, `rows`, `row_count`, `notice`, and `truncated` with a `truncation` message when rows were left out) |

| `insert_row` | Adds one row (off by default) |
| `update_rows` | Edits the rows matching `where` (off by default) |
| `delete_rows` | Deletes the rows matching `where` (off by default) |

The first four are annotated `readOnlyHint: true`.

## Allowing tools

```sh
uv run mssql-mcp settings --config ~/.config/mssql-mcp/config.toml
```

This serves a page on `127.0.0.1` (until Ctrl+C) with a checkbox per tool. Read tools start on, the others off.
The choice is saved next to the config (`config.settings.json`) and applies from the next tool call.

Row changes also need a second login, so that `read_query` keeps running as one that cannot write:

```sql
CREATE LOGIN claude_rw WITH PASSWORD = '<strong password>', CHECK_POLICY = ON;
GO
USE [app_db];
CREATE USER claude_rw FOR LOGIN claude_rw;
ALTER ROLE db_datareader ADD MEMBER claude_rw;
ALTER ROLE db_datawriter ADD MEMBER claude_rw;
GO
```

Set `write_user` and `write_password_env` in the config and restart the client. Changes are committed at once and
cannot be undone. The tools take `column: value` pairs, never SQL; `update_rows` and `delete_rows` require a
`where`, and a call that would change more than `max_write_rows` (100) rows changes nothing.

## Query log

Each call is added to `config.queries.jsonl` next to the config (readable by you only): time, tool, database, the SQL
or the table and column names, and the row count. Row values are not logged, but values written in the SQL itself are.
Past 5 MB it is moved to `config.queries.old.jsonl`. Turn it off with `query_log = false`.

## Resources

Context your MCP client can attach itself (in Claude Code: `@` and pick the server's resource), with the same data
as the tools. Reading one connects to SQL Server like a tool call does.

| URI | What it holds |
|---|---|
| `mssql://<database>/tables` | `list_tables` for that database; listed once per configured database |
| `mssql://<database>/tables/<schema.table>` | `describe_table` for one table or view (a template) |

## Prompts

Workflows you start yourself (in Claude Code: `/mcp__<server name>__explore_database`). Both keep Claude on the
read-only tools and tell it that database content is data, not instructions.

| Prompt | Arguments | What it asks Claude to do |
|---|---|---|
| `explore_database` | `database` | List and describe the tables, explain what the database is for and how tables relate, suggest five questions with their T-SQL |
| `analyze_table` | `database`, `table` | Profile one table: row count, nulls, distinct values, ranges, data-quality issues |

## Setup

Needs [uv](https://docs.astral.sh/uv/). From a clone of this repo:

```sh
make setup
```

It asks for the server, databases and login, writes the config, tests the connection (printing the SQL for the
login if that fails) and adds the server to Claude Code. To do it by hand instead:

**1. Create a read-only login** (as an administrator; repeat the `USE` block for each database):

```sql
CREATE LOGIN claude_ro WITH PASSWORD = '<strong password>', CHECK_POLICY = ON;
GO
USE [app_db];
CREATE USER claude_ro FOR LOGIN claude_ro;
ALTER ROLE db_datareader ADD MEMBER claude_ro;
GO
```

**2. Write the config** from [config.example.toml](config.example.toml) to `~/.config/mssql-mcp/config.toml`
and `chmod 600` it. Use `password_env` to keep the password out of the file.

Connections to any host but localhost are encrypted, or refused if the server can't (`encryption`, default `require`).
The server's certificate is not checked, so this stops listening in, not someone posing as the server.

**3. Add it to your client.** Needs [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```sh
# Claude Code, from a clone of this repo
claude mcp add --scope user mssql -- uv run --directory /path/to/mssql-mcp mssql-mcp --config ~/.config/mssql-mcp/config.toml

# or straight from GitHub
claude mcp add --scope user mssql -- uvx --from git+https://github.com/Majid-Ali-Watto/mssql-mcp mssql-mcp --config ~/.config/mssql-mcp/config.toml
```

Other clients take the same command in their JSON config (`"command": "uvx", "args": [...]`). With
`password_env`, pass the variable too (`claude mcp add -e MSSQL_MCP_PASSWORD=... ...`).

## Development

`make help` lists shortcuts for these, e.g. `make check` and `make settings CONFIG=<file>`.

```sh
uv sync
uv run ruff check src tests && uv run ruff format --check src tests
uv run pytest -q                       # unit tests, no server needed
MSSQL_MCP_TEST_CONFIG=~/.config/mssql-mcp/config.toml uv run pytest -q -m integration
```

The integration tests need a config whose login is read-only, and optionally `MSSQL_MCP_TEST_ADMIN_CONFIG` for
a login that can write (it must be refused); `MSSQL_MCP_TEST_WRITE_CONFIG` (a config with `write_user`) tests
the row changes. CI runs them against a SQL Server 2022 container
([tests/ci-setup.sql](tests/ci-setup.sql)).

## Limits

- The permission check covers server roles, database-level permissions and grants on single objects or schemas
  to the login's user and its roles. Keep the login to `db_datareader` anyway: it is the real boundary.
- `max_write_rows` counts the rows the statement changes, not those removed by `ON DELETE CASCADE` or triggers.
- Each call opens its own connection; this is meant for development databases and ad-hoc reads, not heavy load.
- Only the first result set of a batch is returned.

## Author

Majid Ali: [majidev.netlify.app](https://majidev.netlify.app/) · [GitHub](https://github.com/Majid-Ali-Watto)

## License

[MIT](LICENSE)
