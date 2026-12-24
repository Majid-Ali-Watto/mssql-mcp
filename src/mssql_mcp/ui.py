"""The settings page: a local web form, served only while `mssql-mcp settings` runs."""

from __future__ import annotations

import html
import secrets
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import Config
from .settings import TOOLS, SettingsError, load, save

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>mssql-mcp settings</title><link rel="icon" href="data:,">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root {{ color-scheme: light dark }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 34rem; margin: 2rem auto; padding: 0 1rem }}
fieldset {{ margin: 0 0 1rem; border-radius: 6px }}
label {{ display: block; padding: .25rem 0 }}
button {{ font: inherit; padding: .4rem 1.2rem }}
</style></head><body>
<h1>mssql-mcp settings</h1>
<p>{server}</p>
<p role="status">{status}</p>
<form method="post" action="/?token={token}">
<fieldset><legend>Read tools</legend>{read}</fieldset>
<fieldset><legend>Add, edit and delete tools</legend><p>{write_note}</p>{write}</fieldset>
<button type="submit">Save</button>
</form></body></html>"""


def render(config: Config, path: Path, token: str, status: str = "") -> str:
    try:
        allowed = load(path)
    except SettingsError as e:
        allowed, status = dict.fromkeys(TOOLS, False), f"{e}. Saving replaces it."
    boxes = {True: "", False: ""}
    for name, (default, text) in TOOLS.items():
        checked = " checked" if allowed[name] else ""
        boxes[default] += (
            f'<label><input type="checkbox" name="tool" value="{name}"{checked}> '
            f"<code>{name}</code>: {html.escape(text)}</label>"
        )
    note = (
        f"Run as login '{config.write_user}', at most {config.max_write_rows} rows per call. Changes are permanent."
        if config.write_user
        else "These stay unusable until write_user and write_password_env are set in the config."
    )
    server = f"{config.host}:{config.port}: {', '.join(config.databases)}"
    return PAGE.format(
        server=html.escape(server),
        status=html.escape(status),
        token=token,
        read=boxes[True],
        write=boxes[False],
        write_note=html.escape(note),
    )


def make_server(config: Config, path: Path, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """A server bound to 127.0.0.1 and its URL. The token and Host check keep other web pages out."""
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def _allowed(self) -> bool:
            port = self.server.server_address[1]
            query = parse_qs(urlsplit(self.path).query)
            ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}") and secrets.compare_digest(
                query.get("token", [""])[0].encode(), token.encode()
            )
            if not ok:
                self.send_error(HTTPStatus.FORBIDDEN)
            return ok

        def _page(self, status: str = "") -> None:
            body = render(config, path, token, status).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self._allowed():
                self._page()

        def do_POST(self) -> None:
            if not self._allowed():
                return
            length = min(int(self.headers.get("Content-Length") or 0), 10_000)
            enabled = set(parse_qs(self.rfile.read(length).decode()).get("tool", []))
            try:
                save(path, enabled)
            except OSError as e:
                self._page(f"Not saved: {e}")
                return
            self._page("Saved. It applies from the next tool call.")

        def log_message(self, format: str, *args: object) -> None:
            pass  # the default logs the URL, which holds the token

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server, f"http://127.0.0.1:{server.server_address[1]}/?token={token}"


def serve(config: Config, path: Path, port: int = 0) -> None:
    server, url = make_server(config, path, port)
    print(f"Settings page: {url}\nPress Ctrl+C to stop.", flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
