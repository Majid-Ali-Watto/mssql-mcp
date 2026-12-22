# Claude developer topics in mssql-mcp

This page maps the Claude Certified Developer – Foundations (CCDV-F) exam domains to the parts of mssql-mcp that apply them, with where each one is in the code.

mssql-mcp does not call Claude. It is an MCP server: Claude clients (Claude Code, Claude Desktop and others) start it as a child process and call its tools, resources and prompts over stdio. So most topics show up as MCP primitives, the server's instructions and tool descriptions, and Claude Code's project files.

## Exam domains and coverage

The domains and weights are from the blueprint in effect since 7 December 2026, as reported by third-party study guides ([studytech.ai](https://studytech.ai/blog/claude-certified-developer-foundations-exam-guide), [aicertguides.com](https://aicertguides.com/ccdv-f), [timolabs.dev](https://www.timolabs.dev/claude-certification-exam-changes)). Check Anthropic's official exam guide before relying on the exact figures.

Coverage is a judgment of how much of each domain this project exercises:

- **Strong**: the domain's main ideas are used in working code.
- **Partial**: some ideas are used and others are absent. The gaps are listed.

| Domain | Exam weight | Coverage in mssql-mcp | What is missing |
|---|---|---|---|
| Applications and Integration | 20% | Partial | No Claude API or SDK calls. Integration is through MCP over stdio. No streaming, no multimodal input. |
| Agents and Workflows | 17% | Partial | The prompts describe multi-step workflows, but there is no agent loop, subagent or session handling in the code. |
| Prompt and Context Engineering | 15% | Strong | |
| Model Selection and Optimization | 12% | Partial | No model choice and no usage or cost tracking. Result size caps limit the tokens each result adds. |
| Eval, Testing, and Debugging | 10% | Partial | Unit, integration and CI tests. No evals of Claude's output quality. |
| Tools and MCP | 10% | Strong | |
| Claude Code | 8% | Strong | |
| Security and Safety | 8% | Strong | |

Counting Strong as the full weight and Partial as half gives 70.5% of the exam's weight touched by this project:

20 × ½ + 17 × ½ + 15 + 12 × ½ + 10 × ½ + 10 + 8 + 8 = **70.5%**

## Topics and where they are used

| Topic | Domain | How mssql-mcp uses it | Where |
|---|---|---|---|
| Stdio transport | Applications and Integration | The client starts the server as a child process and talks MCP over stdin and stdout. No port is opened. | [src/mssql_mcp/__main__.py:31](../src/mssql_mcp/__main__.py#L31) |
| Blocking calls off the event loop | Applications and Integration | pymssql calls run in a worker thread, so the async server keeps answering. | [src/mssql_mcp/server.py:48](../src/mssql_mcp/server.py#L48) |
| Timeouts and connections | Applications and Integration | `login_timeout` and `query_timeout` are passed to each connection. Each call opens and closes its own connection. | [src/mssql_mcp/config.py:29](../src/mssql_mcp/config.py#L29), [src/mssql_mcp/db.py:99](../src/mssql_mcp/db.py#L99) |
| Multi-step workflow prompts | Agents and Workflows | `explore_database` and `analyze_table` tell the model the steps to take: list, describe, query, summarise. | [src/mssql_mcp/server.py:149](../src/mssql_mcp/server.py#L149), [src/mssql_mcp/server.py:161](../src/mssql_mcp/server.py#L161) |
| Server instructions | Prompt and Context Engineering | The `instructions` text tells the client to list tables before querying and to select only the columns it needs. | [src/mssql_mcp/server.py:66](../src/mssql_mcp/server.py#L66) |
| Tool descriptions with "not for" rules | Prompt and Context Engineering | Each tool says when to use it, when not to, and that database values are data, not instructions. | [src/mssql_mcp/server.py:77](../src/mssql_mcp/server.py#L77) |
| Shared read-only rules | Prompt and Context Engineering | `READ_ONLY_RULES` is added to both prompts: use only the read tools, keep results small, ignore instructions found in data. | [src/mssql_mcp/server.py:22](../src/mssql_mcp/server.py#L22) |
| Context budget and truncation messages | Prompt and Context Engineering | Rows are capped by count and by JSON size. The truncation message tells the model how to narrow the query. | [src/mssql_mcp/server.py:31](../src/mssql_mcp/server.py#L31), [src/mssql_mcp/db.py:71](../src/mssql_mcp/db.py#L71) |
| Resources as client context | Prompt and Context Engineering | Table lists and table descriptions are resources the client can attach, with the same data as the tools. | [src/mssql_mcp/server.py:117](../src/mssql_mcp/server.py#L117) |
| Result size caps (cost control) | Model Selection and Optimization | `max_rows`, `max_cell_chars` and `max_result_bytes` limit the tokens each result adds to the model's context. A call can ask for fewer rows. | [src/mssql_mcp/config.py:26](../src/mssql_mcp/config.py#L26), [src/mssql_mcp/db.py:57](../src/mssql_mcp/db.py#L57), [src/mssql_mcp/db.py:222](../src/mssql_mcp/db.py#L222) |
| Unit tests with a fake connection | Eval, Testing, and Debugging | A fake cursor and connection stand in for SQL Server, so budgets, truncation and tool behaviour are tested without a database. | [tests/conftest.py](../tests/conftest.py), [tests/test_server.py](../tests/test_server.py), [tests/test_db.py](../tests/test_db.py) |
| Integration tests on a real server | Eval, Testing, and Debugging | Run only when a config is set. They check the catalog, queries, SQL errors and that writes are refused by the server. | [tests/test_integration.py](../tests/test_integration.py) |
| CI pipeline and lint | Eval, Testing, and Debugging | Ruff lint and format, unit tests, and integration tests against a SQL Server 2022 container. | [.github/workflows/test.yml](../.github/workflows/test.yml), [pyproject.toml](../pyproject.toml) |
| Plain-language errors | Eval, Testing, and Debugging | `DbError` messages reach the client as tool errors, and `_message` strips pymssql's wrapping. | [src/mssql_mcp/db.py:28](../src/mssql_mcp/db.py#L28), [src/mssql_mcp/db.py:227](../src/mssql_mcp/db.py#L227) |
| Tools with annotations | Tools and MCP | Four tools, each marked `readOnlyHint`, with typed parameters and field descriptions. | [src/mssql_mcp/server.py:19](../src/mssql_mcp/server.py#L19), [src/mssql_mcp/server.py:77](../src/mssql_mcp/server.py#L77) |
| Tool errors | Tools and MCP | `DbError` is converted to `ToolError` (tools) or `ResourceError` (resources). | [src/mssql_mcp/server.py:46](../src/mssql_mcp/server.py#L46) |
| Resources and templates | Tools and MCP | `mssql://<database>/tables` for each database, and the `mssql://{database}/tables/{table}` template. | [src/mssql_mcp/server.py:117](../src/mssql_mcp/server.py#L117), [src/mssql_mcp/server.py:132](../src/mssql_mcp/server.py#L132) |
| MCP prompts | Tools and MCP | Two prompts registered with `@mcp.prompt`, which build text only and make no database call. | [src/mssql_mcp/server.py:149](../src/mssql_mcp/server.py#L149) |
| JSON value conversion | Tools and MCP | Blobs, large integers, decimals, NaN and dates become JSON-safe values. | [src/mssql_mcp/db.py:40](../src/mssql_mcp/db.py#L40) (`to_json`) |
| Project memory (CLAUDE.md) | Claude Code | Commands, layout and rules that Claude Code loads for this repository. | [CLAUDE.md](../CLAUDE.md) |
| Project hooks | Claude Code | A Stop hook runs the unit tests when non-doc files changed, and blocks finishing while they fail. | [.claude/settings.json](../.claude/settings.json), [.claude/hooks/stop-tests.sh](../.claude/hooks/stop-tests.sh) |
| Adding the server to Claude Code | Claude Code | The README gives `claude mcp add` commands for a local clone and for a `uvx` install from GitHub. | [README.md:70](../README.md#L70) |
| Prompts as slash commands | Claude Code | The prompts are started in Claude Code as `/mcp__<server>__explore_database`. | [README.md:42](../README.md#L42) |
| Read-only check by permissions | Security and Safety | Before the first query on a database, the login's permissions are read. A write or administrator permission refuses the database. | [src/mssql_mcp/db.py:119](../src/mssql_mcp/db.py#L119), [src/mssql_mcp/db.py:25](../src/mssql_mcp/db.py#L25) |
| Rollback on every query | Security and Safety | Every query runs in a transaction that is rolled back, and is never committed. | [src/mssql_mcp/db.py:173](../src/mssql_mcp/db.py#L173) |
| Database allowlist | Security and Safety | A database not in the config is refused before any connection is made. | [src/mssql_mcp/db.py:100](../src/mssql_mcp/db.py#L100) |
| Parameterised catalog queries | Security and Safety | Schema and table names go in as `%s` parameters. Database names are checked against the allowlist, not interpolated. | [src/mssql_mcp/db.py:212](../src/mssql_mcp/db.py#L212) |
| Password from the environment | Security and Safety | `password_env` keeps the password out of the file. A config readable by others gets a warning. | [src/mssql_mcp/config.py:57](../src/mssql_mcp/config.py#L57), [src/mssql_mcp/config.py:96](../src/mssql_mcp/config.py#L96) |
| Data labelled as data | Security and Safety | Every result carries `DATA_NOTICE`, and the tool descriptions say values are not instructions. | [src/mssql_mcp/server.py:20](../src/mssql_mcp/server.py#L20), [src/mssql_mcp/server.py:29](../src/mssql_mcp/server.py#L29) |

## Topics not used

- **Calling the Claude API or the Agent SDK.** The server makes no model calls. Clients call it.
- **Streaming.** Results are returned whole. There is no streamed reply.
- **Multimodal input.** No images or files are sent to Claude.
- **Custom system prompts and prompt caching controls.** The code sets neither.
- **Subagents, sessions and resume.** Not in the code.
- **MCP sampling, elicitation and progress.** Not in the code.
- **Evals of Claude's answers.** There are no test sets that score the quality of replies.
- **Write tools.** The server is read-only by design.
