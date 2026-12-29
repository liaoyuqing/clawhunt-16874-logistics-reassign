"""Baseline v1 dispatch: first assignment and cancellation only."""

import json

from . import billing, notifications, shifts
from .db import tx
from .errors import DispatchError


def assign_order(conn, order_id: int, driver_id: int, now: str) -> dict:
    """First assignment of a NEW order to an active driver at the same station."""
    with tx(conn):
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise DispatchError("ORDER_NOT_FOUND")
        if order["status"] != "NEW":
            raise DispatchError("INVALID_STATE")
        driver = conn.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,)).fetchone()
        if driver is None:
            raise DispatchError("DRIVER_NOT_FOUND")
        if driver["status"] != "ACTIVE" or driver["station_id"] != order["station_id"]:
            raise DispatchError("DRIVER_UNAVAILABLE")
        shifts.reserve(conn, driver_id)
        conn.execute(
            "UPDATE orders SET driver_id = ?, status = 'ASSIGNED', version = version + 1, "
            "sla_first_assigned_at = ? WHERE id = ?",
            (driver_id, now, order_id),
        )
        segment_id = billing.open_segment(conn, order_id, driver_id, 1, now)
        notifications.emit(
            conn, "push", f"driver:{driver_id}", "order.assigned",
            f"assign:{order_id}:driver:{driver_id}",
            {"order_id": order_id}, created_at=now,
        )
        conn.execute(
            "INSERT INTO audit_log(order_id, action, actor, old_driver_id, new_driver_id, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (order_id, "assign", "system", None, driver_id, "{}", now),
        )
    return {
        "status": "assigned",
        "order_id": order_id,
        "driver_id": int(driver_id),
        "version": 1,
        "segment_id": segment_id,
    }


def cancel_order(conn, order_id: int, expected_version: int, now: str) -> dict:
    """Customer cancellation before pickup. Releases capacity and closes open segments."""
    with tx(conn):
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise DispatchError("ORDER_NOT_FOUND")
        if order["status"] not in ("ASSIGNED", "REASSIGNED"):
            raise DispatchError("INVALID_STATE")
        if int(order["version"]) != int(expected_version):
            raise DispatchError("VERSION_CONFLICT")
        if order["driver_id"] is not None:
            shifts.release(conn, order["driver_id"])
        open_segments = conn.execute(
            "SELECT * FROM segments WHERE order_id = ? AND ended_at IS NULL", (order_id,)
        ).fetchall()
        for seg in open_segments:
            billing.close_segment(conn, seg["id"], now)
        conn.execute(
            "UPDATE orders SET status = 'CANCELLED', driver_id = NULL, version = version + 1 WHERE id = ?",
            (order_id,),
        )
        notifications.emit(
            conn, "push", f"customer:{order['customer_id']}", "order.cancelled",
            f"cancel:{order_id}:customer:{order['customer_id']}",
            {"order_id": order_id}, created_at=now,
        )
        if order["driver_id"] is not None:
            notifications.emit(
                conn, "push", f"driver:{order['driver_id']}", "order.cancelled",
                f"cancel:{order_id}:driver:{order['driver_id']}",
                {"order_id": order_id}, created_at=now,
            )
        conn.execute(
            "INSERT INTO audit_log(order_id, action, actor, old_driver_id, new_driver_id, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (order_id, "cancel", "customer", order["driver_id"], None,
             json.dumps({"version": int(order["version"]) + 1}, ensure_ascii=False), now),
        )
    return {
        "status": "cancelled",
        "order_id": order_id,
        "version": int(order["version"]) + 1,
    }
