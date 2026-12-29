"""Reassignment feature (v2) skeleton.

Implement the functions below. The public signatures and semantics are
described in instruction.md. Only files under relayshift/ may be changed.
"""

from .db import tx
from .errors import ReassignError  # re-exported for callers and tests

MAX_REASSIGN = 2


def set_feature_enabled(conn, enabled: bool) -> None:
    """Persist the reassignment feature flag (settings key reassign_enabled)."""
    with tx(conn):
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('reassign_enabled', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            ("1" if enabled else "0",),
        )


def request_reassign(conn, order_id: int, new_driver_id: int, expected_version: int,
                     actor: str, now: str, reason: str = "",
                     idempotency_key: str | None = None) -> dict:
    raise NotImplementedError("request_reassign is not implemented in the starter")


def process_outbox(conn, now: str, limit: int = 100) -> dict:
    raise NotImplementedError("process_outbox is not implemented in the starter")
