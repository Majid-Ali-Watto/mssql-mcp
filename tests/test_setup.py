import shlex
import stat

from mssql_mcp import setup
from mssql_mcp.config import load
from mssql_mcp.db import DbError


def answer(monkeypatch, *answers, password="p\"w\\d'"):
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: password)
    monkeypatch.setattr(setup.shutil, "which", lambda _: None)
    monkeypatch.setattr(setup.Database, "list_tables", lambda self, database: None)


def test_writes_a_private_config(monkeypatch, tmp_path):
    answer(monkeypatch, "", "", "a, b", "")
    path = tmp_path / "new" / "config.toml"
    assert setup.run(path) == 0
    config = load(path)
    assert (config.host, config.port, config.user, config.password) == ("localhost", 1433, "claude_ro", "p\"w\\d'")
    assert config.databases == ("a", "b")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_printed_command_can_be_pasted(monkeypatch, tmp_path, capsys):
    answer(monkeypatch, "", "", "a", "")
    path = tmp_path / "my config.toml"
    assert setup.run(path) == 0
    assert shlex.split(capsys.readouterr().out.splitlines()[-1])[-1] == str(path)


def test_bad_answers_write_nothing(monkeypatch, tmp_path):
    answer(monkeypatch, "", "nope", "a", "")
    assert setup.run(tmp_path / "c.toml") == 2
    assert not (tmp_path / "c.toml").exists()


def test_failed_connection_shows_the_login_sql(monkeypatch, tmp_path, capsys):
    answer(monkeypatch, "", "", "a", "")

    def fail(self, database):
        raise DbError("cannot connect")

    monkeypatch.setattr(setup.Database, "list_tables", fail)
    assert setup.run(tmp_path / "c.toml") == 1
    assert "ALTER ROLE db_datareader ADD MEMBER claude_ro" in capsys.readouterr().out
