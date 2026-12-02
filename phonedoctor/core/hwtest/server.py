"""Tiny local HTTP server for the on-phone test page.

Bound to 127.0.0.1 only; the phone reaches it through `adb reverse`, so the
page counts as a secure origin (http://localhost) and may use camera, mic,
vibration and torch. Every URL contains a random token.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

PAGE = Path(__file__).resolve().parent.parent.parent / "helper_web" / "index.html"
MAX_BODY = 64 * 1024


class PageServer:
    def __init__(self, on_result: Callable[[dict], None] | None = None, page: Path = PAGE):
        self.token = secrets.token_hex(12)
        self.on_result = on_result
        self.page = page
        self._state = {"test": "idle", "seq": 0}
        self._lock = threading.Lock()
        self.results: list[dict] = []
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    @property
    def port(self) -> int:
        assert self.httpd is not None
        return self.httpd.server_address[1]

    def path(self) -> str:
        return f"/t/{self.token}/"

    def set_test(self, test: str) -> None:
        with self._lock:
            self._state = {"test": test, "seq": self._state["seq"] + 1}

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    def start(self) -> int:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # route to our logger
                log.debug("hwtest http: " + fmt, *args)

            def _prefix_ok(self) -> str | None:
                pre = f"/t/{server.token}/"
                return self.path[len(pre):].split("?")[0] if self.path.startswith(pre) else None

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                rest = self._prefix_ok()
                if rest is None:
                    return self._send(404, b"not found", "text/plain")
                if rest in ("", "index.html"):
                    return self._send(200, server.page.read_bytes(), "text/html; charset=utf-8")
                if rest == "api/state":
                    return self._send(200, json.dumps(server.state()).encode(), "application/json")
                return self._send(404, b"not found", "text/plain")

            def do_POST(self):
                rest = self._prefix_ok()
                if rest != "api/result":
                    return self._send(404, b"not found", "text/plain")
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > MAX_BODY:
                    return self._send(413, b"bad size", "text/plain")
                try:
                    data = json.loads(self.rfile.read(n))
                    if not isinstance(data, dict) or "test" not in data or "result" not in data:
                        raise ValueError("missing fields")
                except ValueError:
                    return self._send(400, b"bad json", "text/plain")
                server.results.append(data)
                if server.on_result:
                    try:
                        server.on_result(data)
                    except Exception:
                        log.exception("on_result failed")
                return self._send(200, b'{"ok":true}', "application/json")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="hwtest-http", daemon=True)
        self.thread.start()
        log.info("Hardware test server on 127.0.0.1:%s", self.port)
        return self.port

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
