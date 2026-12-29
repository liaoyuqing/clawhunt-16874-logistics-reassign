#!/usr/bin/env python3
"""Deterministic synthetic seed-data generator for scale checks.

It creates only fictional stations, drivers, customers and orders. No real
person, vehicle, order or credential is involved. The verifier does not need
this dataset; it exists for reproducible volume checks (20 stations, 300
drivers, 200k orders over 90 days by default).
"""

import argparse
import hashlib
import json
import random
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

STARTER = Path(__file__).resolve().parent.parent / "starter"
sys.path.insert(0, str(STARTER))
from relayshift import billing  # noqa: E402
from relayshift.db import connect, init_db  # noqa: E402


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic synthetic RelayShift data")
    parser.add_argument("--orders", type=int, default=200000)
    parser.add_argument("--drivers", type=int, default=300)
    parser.add_argument("--stations", type=int, default=20)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--seed", type=int, default=20261229)
    parser.add_argument("--out", default="relayshift_seed.db")
    args = parser.parse_args(argv)
    out = Path(args.out)
    if out.exists():
        out.unlink()
    rng = random.Random(args.seed)
    started = time.time()
    conn = connect(str(out))
    init_db(conn)
    conn.execute("BEGIN")
    conn.executemany(
        "INSERT INTO drivers(id, name, station_id, status, capacity) VALUES (?, ?, ?, ?, ?)",
        [(i, "Driver-%04d" % i, rng.randint(1, args.stations),
          "ACTIVE" if rng.random() < 0.92 else "INACTIVE", rng.randint(1, 3))
         for i in range(1, args.drivers + 1)],
    )
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    window_seconds = args.days * 86400
    rows = []
    for i in range(1, args.orders + 1):
        pickup = origin + timedelta(seconds=rng.randint(0, window_seconds - 1))
        created = pickup - timedelta(hours=rng.randint(1, 6))
        roll = rng.random()
        status = "COMPLETED" if roll < 0.82 else ("ASSIGNED" if roll < 0.96 else "CANCELLED")
        driver_id = rng.randint(1, args.drivers) if status != "NEW" else None
        rows.append((i, 10000 + rng.randint(1, 50000), rng.randint(1, args.stations),
                     status, driver_id, iso(created), iso(pickup)))
        if i % 20000 == 0:
            conn.executemany(
                "INSERT INTO orders(id, customer_id, station_id, status, driver_id, created_at, pickup_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
            rows.clear()
    if rows:
        conn.executemany(
            "INSERT INTO orders(id, customer_id, station_id, status, driver_id, created_at, pickup_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        rows.clear()
    conn.execute("COMMIT")
    conn.execute("BEGIN")
    # One synthetic segment per assigned/completed order and matching driver load.
    cur = conn.execute(
        "SELECT id, driver_id, status, created_at, pickup_at FROM orders WHERE driver_id IS NOT NULL"
    )
    batch = []
    for order_id, driver_id, status, created_at, pickup_at in cur:
        distance = round(rng.uniform(0.5, 18.0), 2)
        ended = None if status == "ASSIGNED" else pickup_at
        amount = None if status == "ASSIGNED" else billing.quote(distance, created_at)
        batch.append((order_id, driver_id, 1, created_at, ended, distance, amount))
        if status == "ASSIGNED":
            driver_of_assigned = driver_id
            batch.append(("LOAD", driver_of_assigned))
        if len(batch) >= 20000:
            segs = [r for r in batch if r[0] != "LOAD"]
            loads = [r[1] for r in batch if r[0] == "LOAD"]
            if segs:
                conn.executemany(
                    "INSERT INTO segments(order_id, driver_id, seq, started_at, ended_at, distance_km, amount_cents) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", segs)
            for d in loads:
                conn.execute("UPDATE drivers SET active_orders = active_orders + 1 WHERE id = ?", (d,))
            batch.clear()
    if batch:
        segs = [r for r in batch if r[0] != "LOAD"]
        loads = [r[1] for r in batch if r[0] == "LOAD"]
        if segs:
            conn.executemany(
                "INSERT INTO segments(order_id, driver_id, seq, started_at, ended_at, distance_km, amount_cents) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", segs)
        for d in loads:
            conn.execute("UPDATE drivers SET active_orders = active_orders + 1 WHERE id = ?", (d,))
    conn.execute("COMMIT")
    counts = {}
    for table in ("drivers", "orders", "segments", "notifications", "audit_log", "outbox"):
        counts[table] = conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    summary = {
        "seed": args.seed, "stations": args.stations, "drivers": args.drivers,
        "orders_requested": args.orders, "days": args.days, "counts": counts,
        "db_bytes": out.stat().st_size, "db_sha256": digest,
        "duration_seconds": round(time.time() - started, 3),
        "synthetic_only": True,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
