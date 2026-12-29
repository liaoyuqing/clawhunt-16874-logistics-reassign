"""Trusted parent-side harness for the hidden verifier.

Candidate code is never imported into this process. Every candidate API call
runs in a separate worker process (tools/candidate_worker.py); assertions and
all database reads stay in the trusted parent process.
"""

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKER = REPO / "tools" / "candidate_worker.py"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drivers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, station_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE', capacity INTEGER NOT NULL DEFAULT 3, active_orders INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, station_id INTEGER NOT NULL, status TEXT NOT NULL, driver_id INTEGER, version INTEGER NOT NULL DEFAULT 0, sla_first_assigned_at TEXT, reassign_count INTEGER NOT NULL DEFAULT 0, pickup_at TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS segments (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, driver_id INTEGER NOT NULL, seq INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, distance_km REAL NOT NULL DEFAULT 0, amount_cents INTEGER, UNIQUE(order_id, seq));
CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, channel TEXT NOT NULL, recipient TEXT NOT NULL, template TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE, payload TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, old_driver_id INTEGER, new_driver_id INTEGER, detail TEXT, created_at TEXT NOT NULL, event_id TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE, topic TEXT NOT NULL, order_id INTEGER NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, processed_at TEXT);
CREATE TABLE IF NOT EXISTS idempotency (order_id INTEGER NOT NULL, key TEXT NOT NULL, request_hash TEXT NOT NULL, response TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(order_id, key));
"""


class RelayError(Exception):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class DispatchError(RelayError):
    pass


class ReassignError(RelayError):
    pass


class Conn:
    """Trusted parent SQLite connection carrying the database path for workers."""

    def __init__(self, path: str):
        self.path = str(path)
        self._conn = sqlite3.connect(self.path, timeout=30.0, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA journal_mode=WAL")

    def execute(self, *args, **kwargs):
        return self._conn.execute(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self._conn.executescript(*args, **kwargs)

    def close(self):
        return self._conn.close()

    def __getattr__(self, item):
        return getattr(self._conn, item)


def connect(path: str) -> Conn:
    return Conn(path)


def init_db(conn: Conn) -> None:
    conn.executescript(SCHEMA)


import atexit
import threading

_local = threading.local()
_workers = []


class _Worker:
    def __init__(self):
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1, env=env,
        )

    def call(self, request):
        nonce = request["nonce"]
        try:
            self.proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise RuntimeError("candidate worker is not accepting requests: %s" % exc)
        for line in self.proc.stdout:
            if line.startswith("###CALL###"):
                payload = json.loads(line[len("###CALL###"):])
                if payload.get("nonce") == nonce:
                    return payload
        code = self.proc.poll()
        try:
            err = self.proc.stderr.read() if code is not None else ""
        except Exception:
            err = ""
        raise RuntimeError(f"candidate worker exited (code={code}) without a result; stderr tail: {err[-1500:]}")

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.close()
                self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def _worker():
    worker = getattr(_local, "worker", None)
    if worker is None or worker.proc.poll() is not None:
        worker = _Worker()
        _local.worker = worker
        _workers.append(worker)
    return worker


def close_worker():
    worker = getattr(_local, "worker", None)
    if worker is not None:
        worker.close()
        _local.worker = None


atexit.register(lambda: [w.close() for w in _workers])


def _call(func: str, conn: Conn, *args, **kwargs):
    nonce = uuid.uuid4().hex
    request = {
        "nonce": nonce, "func": func, "db": conn.path,
        "args": list(args), "kwargs": kwargs,
    }
    payload = _worker().call(request)
    if payload.get("nonce") != nonce:
        raise RuntimeError(f"candidate worker returned a mismatched nonce for {func}")
    if payload.get("ok"):
        return payload.get("result")
    code = payload.get("error_code")
    message = payload.get("message") or payload.get("error_type") or "candidate error"
    if code:
        if func.startswith("dispatch."):
            raise DispatchError(str(code), message)
        raise ReassignError(str(code), message)
    if payload.get("error_type") == "NotImplementedError":
        raise NotImplementedError(message)
    raise RuntimeError(f"{payload.get('error_type')}: {message}")


class _Dispatch:
    @staticmethod
    def assign_order(conn, *args, **kwargs):
        return _call("dispatch.assign_order", conn, *args, **kwargs)

    @staticmethod
    def cancel_order(conn, *args, **kwargs):
        return _call("dispatch.cancel_order", conn, *args, **kwargs)


class _Billing:
    @staticmethod
    def add_distance(conn, *args, **kwargs):
        return _call("billing.add_distance", conn, *args, **kwargs)

    @staticmethod
    def close_segment(conn, *args, **kwargs):
        return _call("billing.close_segment", conn, *args, **kwargs)


class _Reassign:
    @staticmethod
    def set_feature_enabled(conn, *args, **kwargs):
        return _call("reassign.set_feature_enabled", conn, *args, **kwargs)

    @staticmethod
    def request_reassign(conn, *args, **kwargs):
        return _call("reassign.request_reassign", conn, *args, **kwargs)

    @staticmethod
    def process_outbox(conn, *args, **kwargs):
        return _call("reassign.process_outbox", conn, *args, **kwargs)

    @staticmethod
    def replay_outbox_loop(conn, iterations: int):
        return _call("__replay_outbox_loop", conn, int(iterations))


dispatch = _Dispatch()
billing = _Billing()
reassign = _Reassign()
