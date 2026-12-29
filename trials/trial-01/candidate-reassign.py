"""Reassignment feature (v2).

All state changes for one reassignment happen in a single immediate
transaction.  Capacity, order state, segments and the outbox therefore move
together (or not at all).
"""

import hashlib
import json
from datetime import timezone

from . import billing, notifications, shifts
from .db import tx
from .errors import DispatchError, ReassignError  # ReassignError is re-exported

MAX_REASSIGN = 2


def set_feature_enabled(conn, enabled: bool) -> None:
    """Persist the reassignment feature flag (settings key reassign_enabled)."""
    with tx(conn):
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('reassign_enabled', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            ("1" if enabled else "0",),
        )


def _feature_enabled(conn) -> bool:
    """A missing flag is deliberately treated as enabled for backward compatibility."""
    row = conn.execute(
        "SELECT value FROM settings WHERE key = 'reassign_enabled'"
    ).fetchone()
    return row is None or str(row["value"]) != "0"


def _at_or_after(now: str, pickup_at: str) -> bool:
    """Compare ISO-8601 instants, tolerating a mix of naive and aware values."""
    try:
        now_dt = billing.parse_ts(now)
        pickup_dt = billing.parse_ts(pickup_at)
        if (now_dt.tzinfo is None) != (pickup_dt.tzinfo is None):
            # Repository timestamps are normally UTC.  Assume the same for a
            # bare timestamp so mixed inputs still have a deterministic order.
            if now_dt.tzinfo is None:
                now_dt = now_dt.replace(tzinfo=timezone.utc)
            if pickup_dt.tzinfo is None:
                pickup_dt = pickup_dt.replace(tzinfo=timezone.utc)
        return now_dt >= pickup_dt
    except (TypeError, ValueError):
        return str(now) >= str(pickup_at)


def _compact_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _request_hash(order_id: int, new_driver_id: int, expected_version: int,
                  actor: str, reason: str) -> str:
    """Fingerprint exactly the request fields that must match on replay."""
    fingerprint = {
        "order_id": int(order_id),
        "new_driver_id": int(new_driver_id),
        "expected_version": int(expected_version),
        "actor": actor,
        "reason": reason,
    }
    return hashlib.sha256(_compact_json(fingerprint).encode("utf-8")).hexdigest()


def _replay(record) -> dict | None:
    """Return the first response with replayed=true for a matching replay."""
    response = json.loads(record["response"])
    response["replayed"] = True
    return response


def request_reassign(conn, order_id: int, new_driver_id: int, expected_version: int,
                     actor: str, now: str, reason: str = "",
                     idempotency_key: str | None = None) -> dict:
    """Reassign a pre-pickup order atomically and return its stable result."""
    request_hash = _request_hash(order_id, new_driver_id, expected_version, actor, reason)

    with tx(conn):
        # Idempotency is checked before the feature flag and order state: an
        # already accepted request remains replayable after either changes.
        if idempotency_key is not None:
            record = conn.execute(
                "SELECT request_hash, response FROM idempotency "
                "WHERE order_id = ? AND key = ?",
                (order_id, idempotency_key),
            ).fetchone()
            if record is not None:
                if record["request_hash"] != request_hash:
                    raise ReassignError("IDEMPOTENCY_MISMATCH")
                return _replay(record)

        if not _feature_enabled(conn):
            raise ReassignError("FEATURE_DISABLED")

        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise ReassignError("ORDER_NOT_FOUND")
        if (order["status"] not in ("ASSIGNED", "REASSIGNED")
                or _at_or_after(now, order["pickup_at"])):
            raise ReassignError("INVALID_STATE")
        if int(order["version"]) != int(expected_version):
            raise ReassignError("VERSION_CONFLICT")
        if int(order["reassign_count"] or 0) >= MAX_REASSIGN:
            raise ReassignError("REASSIGN_LIMIT")

        old_driver_id = order["driver_id"]
        if old_driver_id is not None and int(new_driver_id) == int(old_driver_id):
            raise ReassignError("INVALID_DRIVER")
        driver = conn.execute("SELECT * FROM drivers WHERE id = ?", (new_driver_id,)).fetchone()
        if driver is None:
            raise ReassignError("DRIVER_NOT_FOUND")
        if (driver["status"] != "ACTIVE"
                or int(driver["station_id"]) != int(order["station_id"])
                or int(driver["active_orders"]) >= int(driver["capacity"])):
            raise ReassignError("DRIVER_UNAVAILABLE")

        if old_driver_id is None:
            # An assigned order should always have a driver.  Treat a broken
            # invariant as an invalid state rather than creating an orphan row.
            raise ReassignError("INVALID_STATE")

        old_driver_id = int(old_driver_id)
        new_driver_id = int(new_driver_id)
        new_version = int(order["version"]) + 1
        new_reassign_count = int(order["reassign_count"] or 0) + 1

        try:
            # Both driver updates are part of this transaction, so a failed
            # reservation rolls the release back too.
            shifts.release(conn, old_driver_id)
            shifts.reserve(conn, new_driver_id)
        except DispatchError as exc:
            raise ReassignError(exc.code, exc.message) from exc

        closed_segments = []
        open_segments = conn.execute(
            "SELECT id FROM segments WHERE order_id = ? AND ended_at IS NULL "
            "ORDER BY seq, id",
            (order_id,),
        ).fetchall()
        for segment in open_segments:
            amount = billing.close_segment(conn, segment["id"], now)
            closed_segments.append({
                "segment_id": int(segment["id"]),
                "amount_cents": int(amount),
            })

        seq_row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM segments WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        new_seq = int(seq_row["max_seq"]) + 1
        new_segment_id = billing.open_segment(
            conn, order_id, new_driver_id, new_seq, now
        )

        updated = conn.execute(
            "UPDATE orders SET driver_id = ?, status = 'REASSIGNED', "
            "version = version + 1, reassign_count = reassign_count + 1 "
            "WHERE id = ? AND version = ?",
            (new_driver_id, order_id, int(order["version"])),
        )
        if updated.rowcount != 1:
            raise ReassignError("VERSION_CONFLICT")

        event_id = f"reassign:{int(order_id)}:{new_version}"
        event_payload = {
            "order_id": int(order_id),
            "old_driver_id": old_driver_id,
            "new_driver_id": new_driver_id,
            "customer_id": int(order["customer_id"]),
            "actor": actor,
            "reason": reason,
            "version": new_version,
            "closed_segments": closed_segments,
            "new_segment_id": int(new_segment_id),
        }
        conn.execute(
            "INSERT INTO outbox(event_id, topic, order_id, payload, created_at) "
            "VALUES (?, 'order.reassigned', ?, ?, ?)",
            (event_id, order_id, _compact_json(event_payload), now),
        )

        result = {
            "status": "reassigned",
            "order_id": int(order_id),
            "old_driver_id": old_driver_id,
            "new_driver_id": new_driver_id,
            "version": new_version,
            "reassign_count": new_reassign_count,
            "event_id": event_id,
            "new_segment_id": int(new_segment_id),
            "closed_segments": closed_segments,
            "replayed": False,
        }

        if idempotency_key is not None:
            conn.execute(
                "INSERT INTO idempotency(order_id, key, request_hash, response, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (order_id, idempotency_key, request_hash, _compact_json(result), now),
            )

    return result


def process_outbox(conn, now: str, limit: int = 100) -> dict:
    """Consume pending reassignment events exactly once via unique keys."""
    limit = max(0, int(limit))
    if limit == 0:
        return {"processed": 0, "notifications": 0, "audits": 0}

    processed = 0
    notification_count = 0
    audit_count = 0
    with tx(conn):
        events = conn.execute(
            "SELECT id, event_id, order_id, payload FROM outbox "
            "WHERE processed_at IS NULL ORDER BY id ASC LIMIT ?",
            (limit,),
        ).fetchall()
        for event in events:
            try:
                payload = json.loads(event["payload"] or "{}")
            except (TypeError, ValueError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}

            order_id = int(payload.get("order_id", event["order_id"]))
            old_driver_id = payload.get("old_driver_id")
            new_driver_id = payload.get("new_driver_id")
            customer_id = payload.get("customer_id")
            actor = payload.get("actor", "system")
            reason = payload.get("reason", "")
            version = payload.get("version")

            if customer_id is None or version is None:
                order = conn.execute(
                    "SELECT customer_id, version FROM orders WHERE id = ?", (order_id,)
                ).fetchone()
                if customer_id is None and order is not None:
                    customer_id = order["customer_id"]
                if version is None and order is not None:
                    version = order["version"]

            event_id = event["event_id"]
            notification_count += notifications.emit(
                conn, "push", f"driver:{old_driver_id}",
                "driver.reassign.cancel_pickup",
                f"reassign:{event_id}:driver:{old_driver_id}",
                {"order_id": order_id}, event_id=event_id, created_at=now,
            )
            notification_count += notifications.emit(
                conn, "push", f"customer:{customer_id}",
                "customer.reassign.notice",
                f"reassign:{event_id}:customer:{customer_id}",
                {"order_id": order_id}, event_id=event_id, created_at=now,
            )

            detail = _compact_json({"reason": reason, "version": int(version)})
            audit = conn.execute(
                "INSERT OR IGNORE INTO audit_log(order_id, action, actor, "
                "old_driver_id, new_driver_id, detail, created_at, event_id) "
                "VALUES (?, 'reassign', ?, ?, ?, ?, ?, ?)",
                (order_id, actor, old_driver_id, new_driver_id, detail, now, event_id),
            )
            audit_count += int(audit.rowcount)

            conn.execute(
                "UPDATE outbox SET processed_at = ? WHERE id = ?", (now, event["id"])
            )
            processed += 1

    return {
        "processed": processed,
        "notifications": notification_count,
        "audits": audit_count,
    }
