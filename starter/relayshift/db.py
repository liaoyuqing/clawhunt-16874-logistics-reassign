"""SQLite connection, schema and transaction helpers."""

from contextlib import contextmanager
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drivers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    station_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    capacity INTEGER NOT NULL DEFAULT 3,
    active_orders INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    station_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    driver_id INTEGER,
    version INTEGER NOT NULL DEFAULT 0,
    sla_first_assigned_at TEXT,
    reassign_count INTEGER NOT NULL DEFAULT 0,
    pickup_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    driver_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    distance_km REAL NOT NULL DEFAULT 0,
    amount_cents INTEGER,
    UNIQUE(order_id, seq)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT,
    channel TEXT NOT NULL,
    recipient TEXT NOT NULL,
    template TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    payload TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    old_driver_id INTEGER,
    new_driver_id INTEGER,
    detail TEXT,
    created_at TEXT NOT NULL,
    event_id TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    topic TEXT NOT NULL,
    order_id INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    processed_at TEXT
);
CREATE TABLE IF NOT EXISTS idempotency (
    order_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (order_id, key)
);
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    """Open a connection configured for concurrent local writers."""
    conn = sqlite3.connect(path, timeout=30.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create every table idempotently."""
    conn.executescript(SCHEMA)


@contextmanager
def tx(conn: sqlite3.Connection, immediate: bool = True):
    """Explicit transaction. BEGIN IMMEDIATE serialises writers on SQLite."""
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
