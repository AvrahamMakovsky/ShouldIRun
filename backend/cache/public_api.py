"""Bounded read-only beta server, separate from the existing local API."""
import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from cache_api import query

ORIGIN = "https://avrahammakovsky.github.io"
GET_PATHS = {"/health", "/direct", "/shape"}
POST_FIELDS = {"/stops": {"q"}, "/places": {"q", "city"}, "/nearby": {"lat", "lon", "radius"}}
MAX_BODY = 512
MAX_RESPONSE = 1024 * 1024


class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, handler, concurrency=4):
        self.slots = threading.BoundedSemaphore(concurrency)
        super().__init__(address, handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(5)
        return sock, addr

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\nRetry-After: 2\r\n\r\n")
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # Do not emit request data, source addresses or tracebacks.
        pass


def _unique(pairs):
    d = {}
    for key, value in pairs:
        if key in d:
            raise ValueError("duplicate field")
        d[key] = value
    return d


def _invalid_constant(_):
    raise ValueError("invalid number")


def _post_path(path, raw):
    if path not in POST_FIELDS:
        raise LookupError("unknown endpoint")
    data = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    if not isinstance(data, dict) or set(data) - POST_FIELDS[path]:
        raise ValueError("invalid fields")
    if any(type(v) not in (str, int, float) for v in data.values()):
        raise ValueError("invalid field type")
    if path in ("/stops", "/places") and any(type(v) is not str for v in data.values()):
        raise ValueError("invalid search")
    return path + "?" + urlencode(data)


def make_server(gtfs, osm, host="127.0.0.1", port=8082, concurrency=4):
    if not 1 <= concurrency <= 8:
        raise ValueError("invalid concurrency")

    class Handler(BaseHTTPRequestHandler):
        server_version = "ShouldIRun-beta"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _origin_valid(self):
            origins = self.headers.get_all("Origin", [])
            return not origins or origins == [ORIGIN]

        def _respond(self, status, obj=None, preflight=False):
            body = b"" if obj is None else json.dumps(obj, ensure_ascii=False,
                                                        separators=(",", ":")).encode()
            if len(body) > MAX_RESPONSE:
                status, body = 503, b'{"error":"response unavailable"}'
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Vary", "Origin")
            self.send_header("Connection", "close")
            if self.headers.get_all("Origin", []) == [ORIGIN]:
                self.send_header("Access-Control-Allow-Origin", ORIGIN)
                if preflight:
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
            if obj is not None:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
            self.close_connection = True

        def _execute(self, path):
            try:
                data = query(path, gtfs, osm)
            except ValueError:
                return self._respond(400, {"error": "invalid query"})
            except LookupError:
                return self._respond(404, {"error": "not found"})
            except Exception:
                return self._respond(503, {"error": "cache unavailable"})
            return self._respond(200, data)

        def do_GET(self):
            if not self._origin_valid():
                return self._respond(403, {"error": "origin not allowed"})
            if len(self.path) > 1024:
                return self._respond(400, {"error": "invalid query"})
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                return self._respond(400, {"error": "invalid path"})
            if parsed.scheme or parsed.netloc or parsed.fragment:
                return self._respond(400, {"error": "invalid path"})
            if parsed.path in POST_FIELDS:
                return self._respond(405, {"error": "use POST"})
            if parsed.path not in GET_PATHS:
                return self._respond(404, {"error": "not found"})
            return self._execute(self.path)

        def do_POST(self):
            if not self._origin_valid():
                return self._respond(403, {"error": "origin not allowed"})
            if self.path not in POST_FIELDS:
                return self._respond(405, {"error": "method not allowed"})
            if self.headers.get_all("Transfer-Encoding"):
                return self._respond(400, {"error": "unsupported body"})
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                return self._respond(400, {"error": "invalid length"})
            if len(lengths[0]) > 3:
                return self._respond(413, {"error": "body too large"})
            length = int(lengths[0])
            if not 0 < length <= MAX_BODY:
                return self._respond(413, {"error": "body too large"})
            if self.headers.get_content_type() != "application/json":
                return self._respond(415, {"error": "JSON required"})
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError("truncated body")
                path = _post_path(self.path, raw)
            except (ValueError, UnicodeError, OSError):
                return self._respond(400, {"error": "invalid body"})
            return self._execute(path)

        def do_OPTIONS(self):
            if self.headers.get_all("Origin", []) != [ORIGIN]:
                return self._respond(403, {"error": "origin not allowed"})
            method = self.headers.get("Access-Control-Request-Method")
            if len(self.path) > 1024:
                return self._respond(400, {"error": "invalid query"})
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                return self._respond(400, {"error": "invalid path"})
            if parsed.scheme or parsed.netloc or parsed.fragment:
                return self._respond(400, {"error": "invalid path"})
            path = parsed.path
            allowed = ((method == "GET" and path in GET_PATHS) or
                       (method == "POST" and path in POST_FIELDS))
            fields = [x.strip().lower() for x in self.headers.get(
                      "Access-Control-Request-Headers", "").split(",") if x.strip()]
            if not allowed or any(x != "content-type" for x in fields):
                return self._respond(403, {"error": "preflight not allowed"})
            return self._respond(204, preflight=True)

    return BoundedServer((host, port), Handler, concurrency)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("gtfs", type=Path)
    p.add_argument("osm", type=Path)
    p.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "0.0.0.0"])
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8082")))
    p.add_argument("--concurrency", type=int, default=4)
    a = p.parse_args()
    with make_server(a.gtfs, a.osm, a.host, a.port, a.concurrency) as server:
        server.serve_forever()
