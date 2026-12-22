"""mitmproxy addon: capture full request/response flows for restberus."""

import base64
import collections
import os
import random
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from orjson import dumps as _json_dumps  # fast path; bundled in the sidecar image
except ImportError:  # dev/test envs without a prebuilt wheel (e.g. cpython-3.14t)
    import json

    def _json_dumps(obj) -> bytes:
        return json.dumps(obj).encode("utf-8")

DRAIN_PORT = int(os.environ.get("CAPTURE_DRAIN_PORT", "9093"))
MAX_BUFFER_RECORDS = int(os.environ.get("CAPTURE_MAX_BUFFER_RECORDS", "1500"))
MAX_BODY_BYTES = int(os.environ.get("CAPTURE_MAX_BODY_BYTES", str(512 * 1024)))


class Capture:
    """Buffers proxied flows and serves them on a side HTTP drain endpoint."""

    def __init__(
        self,
        drain_port: int = DRAIN_PORT,
        max_buffer_records: int = MAX_BUFFER_RECORDS,
        max_body_bytes: int = MAX_BODY_BYTES,
    ):
        self._drain_port = drain_port
        self._max_buffer_records = max_buffer_records
        self._max_body_bytes = max_body_bytes
        self._epoch = hex(random.getrandbits(32))[2:]
        self._lock = threading.Lock()
        self._buffer: collections.deque = collections.deque(maxlen=max_buffer_records)
        self._seq = 0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
    def record(self, method, path, status, body: bytes, ts: float, request_id: str | None) -> dict:
        """Append one flow to the count-bounded buffer and return the stored record."""
        body = body or b""
        truncated = len(body) > self._max_body_bytes
        if truncated:
            body = body[: self._max_body_bytes]
        encoded = base64.b64encode(body).decode("ascii")
        record = {
            "method": method,
            "path": path,
            "status": status,
            "res_body": encoded,
            "ts": ts,
            "truncated": truncated,
            "request_id": request_id,
        }
        with self._lock:
            self._seq += 1
            record["seq"] = self._seq
            self._buffer.append(record)  # maxlen evicts the oldest flow automatically
        return record

    def drain(self, after: int) -> dict:
        """Return ``{epoch, records}`` for buffered records with ``seq > after``."""
        with self._lock:
            records = [r for r in self._buffer if r["seq"] > after]
        return {"epoch": self._epoch, "records": records}

    # --- mitmproxy hooks --------------------------------------------------
    def request(self, flow) -> None:
        headers = flow.request.headers
        if "x-request-id" not in headers:
            headers["x-request-id"] = str(uuid.uuid4())

    def response(self, flow) -> None:
        try:
            ts = flow.response.timestamp_start or flow.request.timestamp_start or time.time()
            request_id = flow.request.headers.get("x-request-id", None)
            self.record(
                method=flow.request.method,
                path=flow.request.path,
                status=flow.response.status_code,
                body=flow.response.content,
                ts=ts,
                request_id=request_id,
            )
        except Exception as e:
            print(f"Error occurred while processing flow: {e}")
            pass

    def running(self) -> None:
        if self._server is not None:
            return
        capture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):  # silence per-request stderr logging
                pass

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path != "/drain":
                    self.send_response(404)
                    self.end_headers()
                    return
                try:
                    after = int(parse_qs(parsed.query).get("after", ["0"])[0])
                except (ValueError, TypeError):
                    after = 0
                payload = _json_dumps(capture.drain(after))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._server = ThreadingHTTPServer(("0.0.0.0", self._drain_port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def done(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None


addons = [Capture()]
