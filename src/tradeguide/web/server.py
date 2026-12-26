"""A small HTTP server for the screens, on 127.0.0.1 only.

It refuses requests whose Host header is not this computer and posts from other
web pages, so no other site open in your browser can drive it.
"""

from __future__ import annotations

import json
import socketserver
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from .advice import ActionError, App
from . import lessons
from .momentum import momentum_view
from .session import SampleSession

HOST = "127.0.0.1"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/detail": ("detail.html", "text/html; charset=utf-8"),
    "/momentum": ("momentum.html", "text/html; charset=utf-8"),
    "/plan": ("plan.html", "text/html; charset=utf-8"),
    "/check": ("check.html", "text/html; charset=utf-8"),
    "/review": ("review.html", "text/html; charset=utf-8"),
    "/learn": ("learn.html", "text/html; charset=utf-8"),
    "/static/review.js": ("review.js", "text/javascript; charset=utf-8"),
    "/static/learn.js": ("learn.js", "text/javascript; charset=utf-8"),
    "/static/plan.js": ("plan.js", "text/javascript; charset=utf-8"),
    "/static/check.js": ("check.js", "text/javascript; charset=utf-8"),
    "/static/momentum.js": ("momentum.js", "text/javascript; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/static/icon.svg": ("icon.svg", "image/svg+xml"),
    "/static/simple.js": ("simple.js", "text/javascript; charset=utf-8"),
    "/static/detail.js": ("detail.js", "text/javascript; charset=utf-8"),
}


class Screens:
    """What the handler talks to: the app, and the sample controls when there are any."""

    def __init__(self, app: App, sample: SampleSession | None = None):
        self.app = app
        self.sample = sample
        self.lock = threading.Lock()  # one request changes the journal at a time

    def current(self) -> App:
        return self.sample.app if self.sample else self.app


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # HTTPServer.server_bind looks up the host's full DNS name, which can take
        # half a minute on some Macs and is pointless for 127.0.0.1.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = HOST, self.server_address[1]


def make_server(screens: Screens, port: int = 8420) -> ThreadingHTTPServer:
    handler = type("Handler", (_Handler,), {"screens": screens})
    return _LocalServer((HOST, port), handler)


class _Handler(BaseHTTPRequestHandler):
    screens: Screens
    server_version = "tradeguide"

    def log_message(self, *args) -> None:  # keep the terminal quiet
        pass

    # --- guards ------------------------------------------------------------

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return urlparse(origin).hostname in ("127.0.0.1", "localhost")

    # --- routes ------------------------------------------------------------

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._send(HTTPStatus.FORBIDDEN, {"error": "Open the screens at http://127.0.0.1 only."})
        url = urlparse(self.path)
        if url.path in STATIC:
            name, kind = STATIC[url.path]
            body = resources.files("tradeguide.web").joinpath("static", name).read_bytes()
            return self._send_raw(HTTPStatus.OK, body, kind)
        try:
            with self.screens.lock:
                app = self.screens.current()
                if url.path == "/api/state":
                    return self._send(HTTPStatus.OK, app.state())
                if url.path == "/api/plan":
                    return self._send(HTTPStatus.OK, app.plan_view())
                if url.path == "/api/check":
                    return self._send(HTTPStatus.OK, app.check_view())
                if url.path == "/api/review":
                    month = parse_qs(url.query).get("month", [""])[0]
                    return self._send(HTTPStatus.OK, app.review_view(month or None))
                if url.path == "/api/lessons":
                    return self._send(HTTPStatus.OK, {"mode": "SAMPLE DATA" if app.sample else "LIVE",
                                                      "sample": app.sample, "lessons": lessons.as_json()})
                if url.path == "/api/momentum":
                    return self._send(HTTPStatus.OK, momentum_view(app.settings, app.clock(), app.sample))
                if url.path == "/api/detail":
                    symbol = parse_qs(url.query).get("symbol", [""])[0]
                    if not symbol and not app.watchlist:
                        raise ActionError("No shares to show.")
                    return self._send(HTTPStatus.OK, app.detail(symbol or app.watchlist[0]["symbol"]))
        except ActionError as error:
            return self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        if not (self._host_ok() and self._origin_ok()):
            return self._send(HTTPStatus.FORBIDDEN, {"error": "Requests must come from the screens on 127.0.0.1."})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._send(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
        path = urlparse(self.path).path
        try:
            with self.screens.lock:
                app = self.screens.current()
                if path == "/api/bought":
                    return self._send(HTTPStatus.OK, app.bought(str(body["id"]), float(body["price"]), int(body["quantity"])))
                if path == "/api/skip":
                    return self._send(HTTPStatus.OK, app.skipped(str(body["id"])))
                if path == "/api/sold":
                    return self._send(HTTPStatus.OK, app.sold(int(body["id"]), float(body["price"])))
                if path == "/api/plan":
                    return self._send(HTTPStatus.OK, app.save_plan(body))
                if path == "/api/invested":
                    return self._send(HTTPStatus.OK, app.invested(str(body["month"]), float(body["amount"])))
                if path == "/api/check":
                    return self._send(HTTPStatus.OK, app.check_trade(body))
                if path == "/api/placed":
                    return self._send(HTTPStatus.OK, app.placed(body))
                if path == "/api/reviewed":
                    return self._send(HTTPStatus.OK, app.reviewed(str(body.get("note") or "")))
                if path == "/api/holdings_ok":
                    return self._send(HTTPStatus.OK, app.holdings_ok())
                if path == "/api/sample":
                    if self.screens.sample is None:
                        return self._send(HTTPStatus.FORBIDDEN, {"error": "Sample controls exist only in the sample session."})
                    return self._send(HTTPStatus.OK, self.screens.sample.control(str(body.get("action")), body.get("symbol")))
        except (KeyError, TypeError, ValueError) as error:
            if isinstance(error, ActionError):
                return self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            return self._send(HTTPStatus.BAD_REQUEST, {"error": "Missing or invalid fields."})
        self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

    # --- responses -------------------------------------------------------------

    def _send(self, status: HTTPStatus, data: dict) -> None:
        self._send_raw(status, json.dumps(data, default=str).encode(), "application/json")

    def _send_raw(self, status: HTTPStatus, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'")
        self.end_headers()
        self.wfile.write(body)
