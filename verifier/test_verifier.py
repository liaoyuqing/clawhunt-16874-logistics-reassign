"""Hidden acceptance verifier (21 tests). Candidate code runs only in worker processes."""

import json
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from verifier.harness import (  # noqa: E402
    DispatchError, ReassignError, billing, close_worker, connect, dispatch, init_db, reassign,
)

T0 = "2026-03-01T09:00:00Z"
T1 = "2026-03-01T10:00:00Z"
NIGHT = "2026-03-01T23:00:00Z"
PICKUP = "2026-03-02T06:00:00Z"


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="relayshift-test-")
        self._conns = []
        self._td_path = self._td.name
        self.db_path = os.path.join(self._td_path, "relayshift.db")
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for conn in self._conns:
            try:
                conn.close()
            except BaseException:
                pass
        try:
            self._td.cleanup()
        except BaseException:
            pass

    def seed(self, path=None):
        conn = connect(path or self.db_path)
        self._conns.append(conn)
        init_db(conn)
        conn.execute(
            "INSERT INTO drivers(id, name, station_id, status, capacity) VALUES "
            "(1, 'A', 10, 'ACTIVE', 3), (2, 'B', 10, 'ACTIVE', 3), "
            "(3, 'C', 10, 'ACTIVE', 1), (4, 'D', 20, 'ACTIVE', 3), "
            "(5, 'E', 10, 'ACTIVE', 3)"
        )
        conn.execute(
            "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
            "VALUES (100, 900, 10, 'NEW', ?, ?)", (PICKUP, T0)
        )
        dispatch.assign_order(conn, 100, 1, T0)
        return conn

    def total(self, conn, order_id=100):
        return int(conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM segments WHERE order_id = ?", (order_id,)
        ).fetchone()[0])

    def loads(self, conn):
        rows = conn.execute("SELECT id, active_orders FROM drivers ORDER BY id").fetchall()
        return {int(r["id"]): int(r["active_orders"]) for r in rows}

    def order(self, conn):
        return conn.execute("SELECT * FROM orders WHERE id = 100").fetchone()

    def segments(self, conn):
        return conn.execute("SELECT * FROM segments WHERE order_id = 100 ORDER BY seq").fetchall()

    # --- feature flag ---
    def test_01_feature_flag_off_rejects_new_reassign(self):
        conn = self.seed()
        reassign.set_feature_enabled(conn, False)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 2, 1, "ops", T1, idempotency_key="k1")
        self.assertEqual(ctx.exception.code, "FEATURE_DISABLED")
        order = self.order(conn)
        self.assertEqual((order["driver_id"], order["version"], order["status"]), (1, 1, "ASSIGNED"))
        self.assertEqual(self.loads(conn), {1: 1, 2: 0, 3: 0, 4: 0, 5: 0})
        self.assertEqual(len(self.segments(conn)), 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)

    # --- happy path ---
    def test_02_happy_path_reassign_updates_order_capacity_and_outbox(self):
        conn = self.seed()
        result = reassign.request_reassign(
            conn, 100, 2, 1, "ops", T1, reason="breakdown", idempotency_key="k-happy"
        )
        self.assertEqual(result["status"], "reassigned")
        self.assertEqual((result["old_driver_id"], result["new_driver_id"], result["version"]), (1, 2, 2))
        self.assertFalse(result["replayed"])
        order = self.order(conn)
        self.assertEqual(order["status"], "REASSIGNED")
        self.assertEqual(order["driver_id"], 2)
        self.assertEqual(int(order["version"]), 2)
        self.assertEqual(int(order["reassign_count"]), 1)
        self.assertEqual(order["sla_first_assigned_at"], T0)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})
        segs = self.segments(conn)
        self.assertEqual(len(segs), 2)
        self.assertEqual((segs[0]["driver_id"], segs[0]["ended_at"], segs[0]["amount_cents"]), (1, T1, 400))
        self.assertEqual((segs[1]["driver_id"], segs[1]["seq"], segs[1]["ended_at"]), (2, 2, None))
        self.assertEqual(segs[1]["started_at"], T1)
        self.assertEqual(self.total(conn), 400)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM outbox WHERE processed_at IS NULL").fetchone()[0], 1)
        ev = conn.execute("SELECT * FROM outbox").fetchone()
        self.assertEqual(ev["topic"], "order.reassigned")
        self.assertEqual(ev["event_id"], result["event_id"])

    def test_03_audit_and_notifications_after_outbox(self):
        conn = self.seed()
        result = reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="breakdown")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'reassign'").fetchone()[0], 0)
        summary = reassign.process_outbox(conn, T1)
        self.assertEqual(summary["processed"], 1)
        self.assertEqual(summary["notifications"], 2)
        self.assertEqual(summary["audits"], 1)
        notifs = conn.execute(
            "SELECT * FROM notifications WHERE event_id = ? ORDER BY id", (result["event_id"],)
        ).fetchall()
        self.assertEqual(len(notifs), 2)
        by_template = {n["template"]: n for n in notifs}
        old = by_template["driver.reassign.cancel_pickup"]
        self.assertEqual(old["recipient"], "driver:1")
        self.assertEqual(old["dedupe_key"], f"reassign:{result['event_id']}:driver:1")
        customer = by_template["customer.reassign.notice"]
        self.assertEqual(customer["recipient"], "customer:900")
        self.assertEqual(customer["dedupe_key"], f"reassign:{result['event_id']}:customer:900")
        audits = conn.execute("SELECT * FROM audit_log WHERE action = 'reassign'").fetchall()
        self.assertEqual(len(audits), 1)
        self.assertEqual((audits[0]["old_driver_id"], audits[0]["new_driver_id"], audits[0]["actor"]), (1, 2, "ops"))
        self.assertEqual(audits[0]["event_id"], result["event_id"])
        detail = json.loads(audits[0]["detail"])
        self.assertEqual(detail["reason"], "breakdown")
        self.assertEqual(detail["version"], 2)

    # --- idempotency ---
    def test_04_idempotent_replay_and_mismatch(self):
        conn = self.seed()
        first = reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="r", idempotency_key="same")
        second = reassign.request_reassign(
            conn, 100, 2, 1, "ops", "2026-03-01T11:00:00Z", reason="r", idempotency_key="same"
        )
        self.assertTrue(second["replayed"])
        self.assertEqual(second["event_id"], first["event_id"])
        self.assertEqual(second["version"], 2)
        order = self.order(conn)
        self.assertEqual((order["driver_id"], int(order["version"]), int(order["reassign_count"])), (2, 2, 1))
        self.assertEqual(len(self.segments(conn)), 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 3, 1, "ops", T1, reason="r", idempotency_key="same")
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_MISMATCH")
        self.assertEqual(self.order(conn)["driver_id"], 2)

    def test_05_stale_version_conflict(self):
        conn = self.seed()
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 2, 0, "ops", T1)
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")
        self.assertEqual((self.order(conn)["driver_id"], int(self.order(conn)["version"])), (1, 1))
        reassign.request_reassign(conn, 100, 2, 1, "ops", T1)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 3, 1, "ops", T1)
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")
        self.assertEqual(self.order(conn)["driver_id"], 2)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})

    def test_06_reassign_limit(self):
        conn = self.seed()
        r1 = reassign.request_reassign(conn, 100, 2, 1, "ops", T1)
        r2 = reassign.request_reassign(conn, 100, 3, r1["version"], "ops", T1)
        self.assertEqual(r2["version"], 3)
        self.assertEqual(r2["reassign_count"], 2)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 2, 3, "ops", T1)
        self.assertEqual(ctx.exception.code, "REASSIGN_LIMIT")
        order = self.order(conn)
        self.assertEqual((order["driver_id"], int(order["version"]), int(order["reassign_count"])), (3, 3, 2))
        self.assertEqual(self.loads(conn), {1: 0, 2: 0, 3: 1, 4: 0, 5: 0})
        self.assertEqual(len(self.segments(conn)), 3)

    def test_07_feature_off_does_not_rollback_existing_assignment(self):
        conn = self.seed()
        reassign.request_reassign(conn, 100, 2, 1, "ops", T1)
        before = [(s["driver_id"], s["seq"], s["amount_cents"]) for s in self.segments(conn)]
        total_before = self.total(conn)
        reassign.set_feature_enabled(conn, False)
        # The consumer must still deliver the already-successful event while the flag is off.
        summary = reassign.process_outbox(conn, T1)
        self.assertEqual((summary["processed"], summary["notifications"], summary["audits"]), (1, 2, 1))
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE template = 'driver.reassign.cancel_pickup'"
        ).fetchone()[0], 1)
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE template = 'customer.reassign.notice'"
        ).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'reassign'").fetchone()[0], 1)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 3, 2, "ops", T1)
        self.assertEqual(ctx.exception.code, "FEATURE_DISABLED")
        order = self.order(conn)
        self.assertEqual((order["status"], order["driver_id"], int(order["version"])), ("REASSIGNED", 2, 2))
        self.assertEqual([(s["driver_id"], s["seq"], s["amount_cents"]) for s in self.segments(conn)], before)
        self.assertEqual(self.total(conn), total_before)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0], 3)

    # --- billing ---
    def test_08_two_segment_billing_night_band(self):
        conn = self.seed()
        seg1 = self.segments(conn)[0]
        billing.add_distance(conn, seg1["id"], 12.5)
        reassign.request_reassign(conn, 100, 2, 1, "ops", NIGHT)
        segs = self.segments(conn)
        self.assertEqual(segs[0]["amount_cents"], 1525)
        self.assertEqual(segs[0]["ended_at"], NIGHT)
        self.assertIsNone(segs[1]["amount_cents"])
        billing.add_distance(conn, segs[1]["id"], 4.2)
        billing.close_segment(conn, segs[1]["id"], "2026-03-02T00:10:00Z")
        segs = self.segments(conn)
        self.assertEqual(segs[1]["amount_cents"], 1011)
        self.assertEqual(self.total(conn), 2536)
        self.assertEqual(sum(int(s["amount_cents"]) for s in segs), 2536)

    # --- outbox exactly-once ---
    def test_09_outbox_replay_1000_times_exactly_once(self):
        conn = self.seed()
        result = reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="replay")
        first = reassign.process_outbox(conn, T1)
        self.assertEqual((first["processed"], first["notifications"], first["audits"]), (1, 2, 1))
        loop = reassign.replay_outbox_loop(conn, 1000)
        self.assertEqual(loop["iterations"], 1000)
        self.assertEqual(loop["errors"], [])
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE template = 'driver.reassign.cancel_pickup'"
        ).fetchone()[0], 1)
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE template = 'customer.reassign.notice'"
        ).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'reassign'").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0], 3)

    # --- concurrency: each API call runs in its own worker process ---
    def test_10_concurrent_reassign_single_winner(self):
        with tempfile.TemporaryDirectory(prefix="relayshift-race-") as td:
            path = os.path.join(td, "race.db")
            setup = self.seed(path)
            setup.close()
            barrier = threading.Barrier(2)
            results = []

            def worker(driver_id, key):
                try:
                    barrier.wait(timeout=15)
                    try:
                        r = reassign.request_reassign(c_holder["conn"], 100, driver_id, 1, "ops", T1, idempotency_key=key)
                        results.append(("ok", driver_id, r))
                    except ReassignError as exc:
                        results.append(("err", driver_id, exc.code))
                finally:
                    close_worker()

            probe = connect(path)
            c_holder = {"conn": probe}
            try:
                threads = [threading.Thread(target=worker, args=(2, "k2")),
                           threading.Thread(target=worker, args=(3, "k3"))]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=40)
                    self.assertFalse(t.is_alive())
            finally:
                probe.close()
            oks = [r for r in results if r[0] == "ok"]
            errs = [r for r in results if r[0] == "err"]
            self.assertEqual(len(oks), 1, results)
            self.assertEqual(len(errs), 1, results)
            self.assertEqual(errs[0][2], "VERSION_CONFLICT")
            winner = oks[0][1]
            check = connect(path)
            try:
                order = check.execute("SELECT * FROM orders WHERE id = 100").fetchone()
                self.assertEqual((order["driver_id"], int(order["version"]), int(order["reassign_count"])), (winner, 2, 1))
                self.assertEqual(order["status"], "REASSIGNED")
                loads = {int(r["id"]): int(r["active_orders"]) for r in check.execute("SELECT id, active_orders FROM drivers").fetchall()}
                self.assertEqual(loads[1], 0)
                self.assertEqual(loads[winner], 1)
                self.assertEqual(sum(loads.values()), 1)
                self.assertEqual(check.execute("SELECT COUNT(*) FROM segments WHERE order_id = 100").fetchone()[0], 2)
                self.assertEqual(check.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
            finally:
                check.close()

    def test_11_reassign_cancel_race_no_orphan(self):
        for iteration in range(10):
            with tempfile.TemporaryDirectory(prefix="relayshift-race-") as td:
                path = os.path.join(td, "race.db")
                setup = self.seed(path)
                setup.close()
                barrier = threading.Barrier(2)
                results = {}
                probe = connect(path)
                holder = {"conn": probe}

                def do_reassign():
                    try:
                        barrier.wait(timeout=15)
                        try:
                            results["reassign"] = ("ok", reassign.request_reassign(holder["conn"], 100, 2, 1, "ops", T1))
                        except ReassignError as exc:
                            results["reassign"] = ("err", exc.code)
                    finally:
                        close_worker()

                def do_cancel():
                    try:
                        barrier.wait(timeout=15)
                        try:
                            results["cancel"] = ("ok", dispatch.cancel_order(holder["conn"], 100, 1, T1))
                        except DispatchError as exc:
                            results["cancel"] = ("err", exc.code)
                    finally:
                        close_worker()

                try:
                    ts = [threading.Thread(target=do_reassign), threading.Thread(target=do_cancel)]
                    for t in ts:
                        t.start()
                    for t in ts:
                        t.join(timeout=40)
                        self.assertFalse(t.is_alive(), results)
                finally:
                    probe.close()
                oks = [k for k, v in results.items() if v[0] == "ok"]
                self.assertEqual(len(oks), 1, results)
                self.assertEqual(sorted(results.keys()), ["cancel", "reassign"])
                check = connect(path)
                try:
                    order = check.execute("SELECT * FROM orders WHERE id = 100").fetchone()
                    segs = check.execute("SELECT * FROM segments WHERE order_id = 100 ORDER BY seq").fetchall()
                    loads = {int(r["id"]): int(r["active_orders"]) for r in check.execute("SELECT id, active_orders FROM drivers").fetchall()}
                    self.assertEqual(int(order["version"]), 2)
                    if results["cancel"][0] == "ok":
                        self.assertEqual((order["status"], order["driver_id"]), ("CANCELLED", None))
                        self.assertTrue(all(s["ended_at"] is not None for s in segs))
                        self.assertEqual(sum(loads.values()), 0)
                        self.assertEqual(results["reassign"][0], "err")
                        self.assertIn(results["reassign"][1], ("VERSION_CONFLICT", "INVALID_STATE"))
                    else:
                        self.assertEqual(results["cancel"], ("err", "VERSION_CONFLICT"))
                        self.assertEqual((order["status"], order["driver_id"]), ("REASSIGNED", 2))
                        self.assertEqual(len(segs), 2)
                        self.assertEqual(sum(1 for s in segs if s["ended_at"] is None), 1)
                        self.assertEqual(loads, {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})
                    self.assertEqual(results["reassign"][0], "ok" if results["cancel"][0] == "err" else "err")
                finally:
                    check.close()

    # --- state machine edges ---
    def test_12_reassign_after_pickup_rejected(self):
        conn = self.seed()
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 2, 1, "ops", PICKUP)
        self.assertEqual(ctx.exception.code, "INVALID_STATE")
        reassign.request_reassign(conn, 100, 2, 1, "ops", T1)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 3, 2, "ops", "2026-03-02T07:00:00Z")
        self.assertEqual(ctx.exception.code, "INVALID_STATE")
        self.assertEqual((self.order(conn)["driver_id"], int(self.order(conn)["version"])), (2, 2))

    def test_13_driver_capacity_and_target_guards(self):
        conn = self.seed()
        conn.execute(
            "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
            "VALUES (101, 901, 10, 'NEW', ?, ?)", (PICKUP, T0)
        )
        dispatch.assign_order(conn, 101, 3, T0)
        for target, code in ((1, "INVALID_DRIVER"), (3, "DRIVER_UNAVAILABLE"), (4, "DRIVER_UNAVAILABLE"), (99, "DRIVER_NOT_FOUND")):
            with self.assertRaises(ReassignError) as ctx:
                reassign.request_reassign(conn, 100, target, 1, "ops", T1)
            self.assertEqual(ctx.exception.code, code, target)
        order = self.order(conn)
        self.assertEqual((order["driver_id"], int(order["version"])), (1, 1))
        self.assertEqual(self.loads(conn), {1: 1, 2: 0, 3: 1, 4: 0, 5: 0})
        self.assertEqual(len(self.segments(conn)), 1)

    def test_14_cancel_cleans_up_and_blocks_reassign(self):
        conn = self.seed()
        seg = self.segments(conn)[0]
        billing.add_distance(conn, seg["id"], 3.0)
        result = dispatch.cancel_order(conn, 100, 1, T1)
        self.assertEqual((result["status"], result["version"]), ("cancelled", 2))
        order = self.order(conn)
        self.assertEqual((order["status"], order["driver_id"]), ("CANCELLED", None))
        self.assertEqual(self.loads(conn), {1: 0, 2: 0, 3: 0, 4: 0, 5: 0})
        segs = self.segments(conn)
        self.assertIsNotNone(segs[0]["ended_at"])
        self.assertEqual(segs[0]["amount_cents"], 670)
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 2, 2, "ops", T1)
        self.assertEqual(ctx.exception.code, "INVALID_STATE")
        self.assertEqual((self.order(conn)["driver_id"], self.order(conn)["status"]), (None, "CANCELLED"))

    def test_15_v1_assign_still_works(self):
        conn = self.seed()
        conn.execute(
            "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
            "VALUES (101, 901, 10, 'NEW', ?, ?)", (PICKUP, T0)
        )
        result = dispatch.assign_order(conn, 101, 2, T0)
        self.assertEqual((result["status"], result["version"]), ("assigned", 1))
        order = conn.execute("SELECT * FROM orders WHERE id = 101").fetchone()
        self.assertEqual((order["driver_id"], order["status"]), (2, "ASSIGNED"))
        self.assertEqual(self.loads(conn), {1: 1, 2: 1, 3: 0, 4: 0, 5: 0})
        with self.assertRaises(DispatchError) as ctx:
            dispatch.assign_order(conn, 101, 1, T0)
        self.assertEqual(ctx.exception.code, "INVALID_STATE")

    def test_16_unknown_order_and_reassign_flow_after_cancel_reassign(self):
        conn = self.seed()
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 999, 2, 1, "ops", T1)
        self.assertEqual(ctx.exception.code, "ORDER_NOT_FOUND")
        reassign.request_reassign(conn, 100, 2, 1, "ops", T1)
        result = dispatch.cancel_order(conn, 100, 2, "2026-03-01T11:00:00Z")
        self.assertEqual((result["status"], result["version"]), ("cancelled", 3))
        order = self.order(conn)
        self.assertEqual((order["status"], order["driver_id"], int(order["version"])), ("CANCELLED", None, 3))
        self.assertEqual(self.loads(conn), {1: 0, 2: 0, 3: 0, 4: 0, 5: 0})
        self.assertEqual(sum(1 for s in self.segments(conn) if s["ended_at"] is None), 0)

    # --- added coverage from independent review ---
    def test_17_idempotency_mismatch_for_each_request_field(self):
        conn = self.seed()
        reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="r", idempotency_key="same")
        variants = [
            (2, 1, "other", "r"),
            (2, 1, "ops", "other"),
            (2, 0, "ops", "r"),
            (3, 1, "ops", "r"),
        ]
        for driver_id, expected_version, actor, reason in variants:
            with self.assertRaises(ReassignError) as ctx:
                reassign.request_reassign(conn, 100, driver_id, expected_version, actor, T1,
                                          reason=reason, idempotency_key="same")
            self.assertEqual(ctx.exception.code, "IDEMPOTENCY_MISMATCH")
        order = self.order(conn)
        self.assertEqual((order["driver_id"], int(order["version"]), int(order["reassign_count"])), (2, 2, 1))
        self.assertEqual(len(self.segments(conn)), 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})

    def test_18_response_contains_new_segment_and_closed_segments(self):
        conn = self.seed()
        first_segment_id = int(self.segments(conn)[0]["id"])
        result = reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="fields")
        segs = self.segments(conn)
        self.assertEqual(result["closed_segments"], [{"segment_id": first_segment_id, "amount_cents": 400}])
        self.assertEqual(result["new_segment_id"], int(segs[1]["id"]))
        self.assertEqual(result["reassign_count"], 1)
        self.assertTrue(result["event_id"])

    def test_19_inactive_driver_rejected(self):
        conn = self.seed()
        conn.execute("UPDATE drivers SET status = 'INACTIVE' WHERE id = 5")
        with self.assertRaises(ReassignError) as ctx:
            reassign.request_reassign(conn, 100, 5, 1, "ops", T1)
        self.assertEqual(ctx.exception.code, "DRIVER_UNAVAILABLE")
        self.assertEqual((self.order(conn)["driver_id"], self.loads(conn)), (1, {1: 1, 2: 0, 3: 0, 4: 0, 5: 0}))

    def test_20_outbox_limit_and_id_order(self):
        conn = self.seed()
        conn.execute(
            "INSERT INTO orders(id, customer_id, station_id, status, pickup_at, created_at) "
            "VALUES (101, 901, 10, 'NEW', ?, ?)", (PICKUP, T0)
        )
        dispatch.assign_order(conn, 101, 2, T0)
        r1 = reassign.request_reassign(conn, 100, 3, 1, "ops", T1, reason="first")
        r2 = reassign.request_reassign(conn, 101, 5, 1, "ops", T1, reason="second")
        s1 = reassign.process_outbox(conn, T1, limit=1)
        self.assertEqual((s1["processed"], s1["notifications"], s1["audits"]), (1, 2, 1))
        processed_ids = [row["event_id"] for row in conn.execute("SELECT event_id FROM outbox WHERE processed_at IS NOT NULL").fetchall()]
        self.assertEqual(processed_ids, [r1["event_id"]])
        n1 = conn.execute("SELECT COUNT(*) FROM notifications WHERE event_id = ?", (r1["event_id"],)).fetchone()[0]
        n2 = conn.execute("SELECT COUNT(*) FROM notifications WHERE event_id = ?", (r2["event_id"],)).fetchone()[0]
        self.assertEqual((n1, n2), (2, 0))
        s2 = reassign.process_outbox(conn, "2026-03-01T11:00:00Z", limit=10)
        self.assertEqual((s2["processed"], s2["notifications"], s2["audits"]), (1, 2, 1))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0], 6)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'reassign'").fetchone()[0], 2)
        ids = [row["id"] for row in conn.execute("SELECT id FROM notifications WHERE event_id IN (?, ?) ORDER BY id", (r1["event_id"], r2["event_id"])).fetchall()]
        self.assertEqual(len(ids), 4)

    def test_21_replay_still_works_after_feature_disabled(self):
        conn = self.seed()
        first = reassign.request_reassign(conn, 100, 2, 1, "ops", T1, reason="frozen", idempotency_key="frozen")
        reassign.set_feature_enabled(conn, False)
        second = reassign.request_reassign(conn, 100, 2, 1, "ops", "2026-03-01T11:30:00Z",
                                            reason="frozen", idempotency_key="frozen")
        self.assertTrue(second["replayed"])
        self.assertEqual(second["event_id"], first["event_id"])
        self.assertEqual(second["version"], 2)
        order = self.order(conn)
        self.assertEqual((order["driver_id"], int(order["version"]), int(order["reassign_count"])), (2, 2, 1))
        self.assertEqual(len(self.segments(conn)), 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        self.assertEqual(self.loads(conn), {1: 0, 2: 1, 3: 0, 4: 0, 5: 0})


if __name__ == "__main__":
    unittest.main(verbosity=2)
