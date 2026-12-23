"""Read-only call monitor. HTTP workers never access native SIP objects."""
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from ipaddress import IPv4Address, IPv4Network
import json
import logging
from threading import BoundedSemaphore, Lock, Thread
import time


@dataclass(frozen=True)
class Call:
    number: int
    source: str
    started: str
    start_clock: float
    status: str
    destination: str = ""
    connected: float | None = None

    def row(self, now):
        return dict(id=self.number, source=self.source, started=self.started,
                    status=self.status, destination=self.destination,
                    elapsed=int(now - self.start_clock),
                    talk=None if self.connected is None else int(now - self.connected))


class CallLog:
    def __init__(self, config, capacity):
        self.config = config
        self.capacity = capacity
        self.active = {}
        self.history = deque(maxlen=config.history_limit)
        self.sequence = 0
        self.lock = Lock()

    def start(self, source, busy=False):
        with self.lock:
            self.sequence += 1
            now = time.monotonic()
            call = Call(self.sequence, source, datetime.now(timezone.utc).isoformat(),
                        now, "Busy" if busy else "Answering")
            if busy:
                self.history.appendleft(call.row(now))
            else:
                self.active[call.number] = call
            return call.number

    def update(self, number, status, destination=""):
        with self.lock:
            call = self.active[number]
            changes = {"status": status}
            if status == "Connected" and call.connected is None:
                changes["connected"] = time.monotonic()
            if destination and self.config.show_destination:
                changes["destination"] = destination
            self.active[number] = replace(call, **changes)

    def finish(self, number, outcome=None):
        with self.lock:
            call = self.active.pop(number)
            status = outcome or ("Completed" if call.connected is not None else "Unanswered")
            self.history.appendleft(replace(call, status=status).row(time.monotonic()))

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            return dict(capacity=self.capacity, mode=self.config.mode,
                        show_destination=self.config.show_destination,
                        active=[call.row(now) for call in self.active.values()],
                        history=list(self.history))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        # Do not let a third-party hostname resolve to the private API.
        if self.server.calls.config.mode == "private":
            host = self.headers.get("Host", "").lower().split(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(403)
                return
        if self.path == "/api/calls":
            mime = "application/json"
            data = json.dumps(self.server.calls.snapshot()).encode()
        elif self.path in self.server.assets:
            mime, data = self.server.assets[self.path]
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, calls):
        self.calls = calls
        self.network = IPv4Network(calls.config.allowed_network)
        self.slots = BoundedSemaphore(16)
        self.assets = {
            path: (mime, files(__package__).joinpath("dashboard." + ext).read_bytes())
            for path, mime, ext in (("/", "text/html", "html"),
                                    ("/dashboard.css", "text/css", "css"),
                                    ("/dashboard.js", "text/javascript", "js"))
        }
        super().__init__((calls.config.bind, calls.config.port), Handler)

    def verify_request(self, request, client_address):
        return IPv4Address(client_address[0]) in self.network

    def process_request(self, request, client_address):
        request.settimeout(5)
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


@contextmanager
def serve_dashboard(calls):
    if calls is None:
        yield
        return
    with DashboardServer(calls) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            logging.info("Call dashboard at http://%s:%d/", *server.server_address)
            yield server
        finally:
            server.shutdown()
            thread.join()
