"""Public baseline tests for the v1 modules (they pass on the starter)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from relayshift import billing, dispatch  # noqa: E402
from relayshift.db import connect, init_db  # noqa: E402
from relayshift.errors import DispatchError  # noqa: E402

T0 = "2026-03-01T09:00:00Z"
PICKUP = "2026-03-02T06:00:00Z"


def seed():
    conn = connect()
    init_db(conn)
    conn.execute(
        "INSERT INTO drivers(id, name, station_id, status, capacity) VALUES "
        "(1, 'A', 10, 'ACTIVE', 2), (2, 'B', 10, 'ACTIVE', 1), (3, 'C', 20, 'ACTIVE', 2)"
    )
    conn.execute(
        "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
        "VALUES (100, 900, 10, 'NEW', ?, ?)", (PICKUP, T0)
    )
    return conn


class BaselineTests(unittest.TestCase):
    def test_quote_day_and_night_band(self):
        self.assertEqual(billing.quote(10, "2026-03-01T09:00:00Z"), 1300)
        self.assertEqual(billing.quote(10, "2026-03-01T23:00:00Z"), 1690)

    def test_assign_reserves_capacity_and_opens_segment(self):
        conn = seed()
        result = dispatch.assign_order(conn, 100, 1, T0)
        self.assertEqual(result["status"], "assigned")
        order = conn.execute("SELECT * FROM orders WHERE id = 100").fetchone()
        self.assertEqual((order["status"], order["driver_id"], order["version"]), ("ASSIGNED", 1, 1))
        self.assertEqual(order["sla_first_assigned_at"], T0)
        self.assertEqual(conn.execute("SELECT active_orders FROM drivers WHERE id = 1").fetchone()[0], 1)
        seg = conn.execute("SELECT * FROM segments WHERE order_id = 100").fetchone()
        self.assertEqual((seg["seq"], seg["driver_id"], seg["ended_at"]), (1, 1, None))

    def test_capacity_is_enforced(self):
        conn = seed()
        dispatch.assign_order(conn, 100, 2, T0)
        conn.execute(
            "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
            "VALUES (101, 901, 10, 'NEW', ?, ?)", (PICKUP, T0)
        )
        with self.assertRaises(DispatchError) as ctx:
            dispatch.assign_order(conn, 101, 2, T0)
        self.assertEqual(ctx.exception.code, "DRIVER_UNAVAILABLE")

    def test_cancel_releases_capacity_and_closes_segment(self):
        conn = seed()
        dispatch.assign_order(conn, 100, 1, T0)
        seg = conn.execute("SELECT id FROM segments WHERE order_id = 100").fetchone()
        billing.add_distance(conn, seg["id"], 3.0)
        result = dispatch.cancel_order(conn, 100, 1, "2026-03-01T10:00:00Z")
        self.assertEqual((result["status"], result["version"]), ("cancelled", 2))
        order = conn.execute("SELECT * FROM orders WHERE id = 100").fetchone()
        self.assertEqual((order["status"], order["driver_id"]), ("CANCELLED", None))
        self.assertEqual(conn.execute("SELECT active_orders FROM drivers WHERE id = 1").fetchone()[0], 0)
        seg = conn.execute("SELECT * FROM segments WHERE order_id = 100").fetchone()
        self.assertIsNotNone(seg["ended_at"])
        self.assertEqual(seg["amount_cents"], 670)


if __name__ == "__main__":
    unittest.main()
