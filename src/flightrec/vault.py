"""Content vault: an encrypted, short-retention store fed by the Collector's content path.

* ``POST /v1/traces``: OTLP/HTTP protobuf ingestion (bearer ``VAULT_INGEST_TOKEN``)
* ``GET /traces/<trace_id>``: decrypted spans, for a named reader; each access is logged
* ``DELETE /conversations/<id>``: right to erasure (also logged)

Configuration: ``VAULT_KEY`` (Fernet), ``VAULT_READERS`` (``alice=token1,bob=token2``),
``VAULT_DB``, ``VAULT_RETENTION_DAYS``. SQLite keeps the demo small; use PostgreSQL or S3 with
KMS in production.
"""

from __future__ import annotations

import gzip
import hmac
import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote

from cryptography.fernet import Fernet
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.common.v1.common_pb2 import AnyValue

from . import semconv as sc

MAX_BODY = 64 * 1024 * 1024
SCHEMA = """
PRAGMA secure_delete = ON;
CREATE TABLE IF NOT EXISTS content (
  trace_id TEXT, span_id TEXT, tenant TEXT, conversation_id TEXT,
  start_ns INTEGER, stored_at REAL, payload BLOB, PRIMARY KEY (trace_id, span_id));
CREATE INDEX IF NOT EXISTS by_conversation ON content (conversation_id);
CREATE TABLE IF NOT EXISTS audit (at REAL, reader TEXT, action TEXT, target TEXT, rows INTEGER);
"""


@dataclass(frozen=True)
class StoredSpan:
    trace_id: str
    span_id: str
    parent_id: str
    name: str
    start_ns: int
    end_ns: int
    attributes: dict[str, Any] = field(default_factory=dict)


def _value(v: AnyValue) -> Any:
    kind = v.WhichOneof("value")
    if kind == "array_value":
        return [_value(x) for x in v.array_value.values]
    if kind == "kvlist_value":
        return {kv.key: _value(kv.value) for kv in v.kvlist_value.values}
    return getattr(v, kind) if kind else None


def parse_otlp(body: bytes) -> list[StoredSpan]:
    request = ExportTraceServiceRequest.FromString(body)
    return [
        StoredSpan(
            trace_id=s.trace_id.hex(),
            span_id=s.span_id.hex(),
            parent_id=s.parent_span_id.hex(),
            name=s.name,
            start_ns=s.start_time_unix_nano,
            end_ns=s.end_time_unix_nano,
            attributes={kv.key: _value(kv.value) for kv in s.attributes},
        )
        for rs in request.resource_spans
        for ss in rs.scope_spans
        for s in ss.spans
    ]


class Vault:
    def __init__(self, path: str, key: str | bytes, retention_days: float = 7) -> None:
        self._fernet = Fernet(key)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._retention_s = retention_days * 86_400

    def store(self, spans: Iterable[StoredSpan]) -> int:
        now = time.time()
        rows = [
            (
                s.trace_id,
                s.span_id,
                s.attributes.get(sc.TENANT, "unknown"),
                s.attributes.get(sc.CONVERSATION_ID),
                s.start_ns,
                now,
                self._fernet.encrypt(json.dumps(vars(s)).encode()),
            )
            for s in spans
        ]
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO content VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def purge(self) -> int:
        with self._lock, self._db:
            limit = time.time() - self._retention_s
            return self._db.execute("DELETE FROM content WHERE stored_at < ?", (limit,)).rowcount

    def _audit(self, reader: str, action: str, target: str, rows: int) -> None:
        entry = (time.time(), reader, action, target, rows)
        self._db.execute("INSERT INTO audit VALUES (?,?,?,?,?)", entry)

    def read(self, trace_id: str, reader: str) -> list[StoredSpan]:
        """Unexpired spans of a trace, in start order. The access is logged, even when empty."""
        with self._lock, self._db:
            rows = self._db.execute(
                "SELECT payload FROM content WHERE trace_id = ? AND stored_at >= ? "
                "ORDER BY start_ns",
                (trace_id, time.time() - self._retention_s),
            ).fetchall()
            self._audit(reader, "read", trace_id, len(rows))
        return [StoredSpan(**json.loads(self._fernet.decrypt(r[0]))) for r in rows]

    def erase(self, conversation_id: str, reader: str) -> int:
        with self._lock, self._db:
            n = self._db.execute(
                "DELETE FROM content WHERE conversation_id = ?", (conversation_id,)
            ).rowcount
            self._audit(reader, "erase", conversation_id, n)
        return n

    def audit_log(self) -> list[tuple[str, str, str, int]]:
        with self._lock:
            return self._db.execute(
                "SELECT reader, action, target, rows FROM audit ORDER BY at"
            ).fetchall()


def make_server(
    vault: Vault, host: str, port: int, ingest_token: str, readers: dict[str, str]
) -> ThreadingHTTPServer:
    """``readers`` maps a person's name to their token."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # the audit table is the log
            pass

        def _reply(self, status: int, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _token_is(self, expected: str) -> bool:
            given = self.headers.get("Authorization", "").encode()
            return hmac.compare_digest(given, f"Bearer {expected}".encode())

        def _reader(self) -> str | None:
            return next((name for name, token in readers.items() if self._token_is(token)), None)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            if self.path != "/v1/traces" or length > MAX_BODY or not self._token_is(ingest_token):
                self.close_connection = True  # the body was not consumed
                return self._reply(401 if self.path == "/v1/traces" else 404, b"{}")
            body = self.rfile.read(length)
            try:
                if self.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                vault.store(parse_otlp(body))
            except (DecodeError, OSError, EOFError):
                return self._reply(400, b"{}")
            ok = ExportTraceServiceResponse().SerializeToString()
            self._reply(200, ok, "application/x-protobuf")

        def do_GET(self) -> None:
            if self.path == "/health":
                return self._reply(200, b'{"status": "ok"}')
            reader = self._reader()
            if reader is None:
                return self._reply(401, b"{}")
            if not self.path.startswith("/traces/"):
                return self._reply(404, b"{}")
            spans = vault.read(self.path.removeprefix("/traces/"), reader)
            self._reply(200, json.dumps([vars(s) for s in spans]).encode())

        def do_DELETE(self) -> None:
            reader = self._reader()
            if reader is None:
                return self._reply(401, b"{}")
            if not self.path.startswith("/conversations/"):
                return self._reply(404, b"{}")
            erased = vault.erase(unquote(self.path.removeprefix("/conversations/")), reader)
            self._reply(200, json.dumps({"erased_spans": erased}).encode())

    return ThreadingHTTPServer((host, port), Handler)


def serve(host: str = "0.0.0.0", port: int = 4319) -> None:
    vault = Vault(
        os.environ.get("VAULT_DB", "vault.db"),
        os.environ["VAULT_KEY"],
        float(os.environ.get("VAULT_RETENTION_DAYS", "7")),
    )
    readers = dict(r.split("=", 1) for r in os.environ["VAULT_READERS"].split(",") if r)

    def purge_forever() -> None:
        while True:
            vault.purge()
            time.sleep(3600)

    threading.Thread(target=purge_forever, daemon=True).start()
    server = make_server(vault, host, port, os.environ["VAULT_INGEST_TOKEN"], readers)
    print(f"content vault listening on {host}:{port}", flush=True)
    server.serve_forever()
