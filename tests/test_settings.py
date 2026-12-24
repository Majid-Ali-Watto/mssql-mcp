import threading
import urllib.error
import urllib.request

import pytest

from mssql_mcp.config import parse
from mssql_mcp.settings import TOOLS, SettingsError, load, save
from mssql_mcp.ui import make_server

CONFIG = parse({"host": "h", "user": "u", "password": "p", "databases": ["a"]})
READS = {"list_databases", "list_tables", "describe_table", "read_query"}


def on(path):
    return {name for name, allowed in load(path).items() if allowed}


def test_only_reads_are_on_by_default(tmp_path):
    assert on(tmp_path / "missing.json") == READS


def test_save_and_load(tmp_path):
    path = tmp_path / "s.json"
    save(path, {"insert_row", "nonsense"})
    assert on(path) == {"insert_row"}
    path.write_text('{"tools": {"delete_rows": "false"}}')
    assert on(path) == READS


@pytest.mark.parametrize("text", ["", "[]", '{"tools": []}', "{}"])
def test_broken_file_allows_nothing(tmp_path, text):
    path = tmp_path / "s.json"
    path.write_text(text)
    with pytest.raises(SettingsError):
        load(path)


def test_settings_page(tmp_path):
    path = tmp_path / "s.json"
    server, url = make_server(CONFIG, path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        page = urllib.request.urlopen(url).read().decode()
        assert page.count(" checked>") == len(READS) and page.count('type="checkbox"') == len(TOOLS)

        for request in (
            urllib.request.Request(url.split("?")[0], data=b"tool=delete_rows"),
            urllib.request.Request(url, data=b"tool=delete_rows", headers={"Host": "evil.example"}),
        ):
            with pytest.raises(urllib.error.HTTPError, match="403"):
                urllib.request.urlopen(request)
        assert not path.exists()

        assert "Saved." in urllib.request.urlopen(url, data=b"tool=delete_rows").read().decode()
        assert on(path) == {"delete_rows"}
    finally:
        server.shutdown()
        server.server_close()
