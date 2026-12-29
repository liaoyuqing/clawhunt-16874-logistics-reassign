"""Segment-based order billing. Money is stored in integer cents."""

from datetime import datetime

BASE_FEE_CENTS = 400
PER_KM_CENTS = 90
DAY_MULTIPLIER_BP = 10000
NIGHT_MULTIPLIER_BP = 13000
DAY_START_HOUR = 6
DAY_END_HOUR = 22


def parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 timestamp; a trailing Z means UTC."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def band_multiplier_bp(started_at: str) -> int:
    """Day band is [06:00, 22:00); night band is everything else."""
    hour = parse_ts(started_at).hour
    if DAY_START_HOUR <= hour < DAY_END_HOUR:
        return DAY_MULTIPLIER_BP
    return NIGHT_MULTIPLIER_BP


def quote(distance_km: float, started_at: str) -> int:
    """base + per-km, multiplied by the band in force when the segment started, half-up."""
    raw = BASE_FEE_CENTS + PER_KM_CENTS * float(distance_km)
    return int(raw * band_multiplier_bp(started_at) / 10000 + 0.5)


def open_segment(conn, order_id: int, driver_id: int, seq: int, started_at: str) -> int:
    cur = conn.execute(
        "INSERT INTO segments(order_id, driver_id, seq, started_at) VALUES (?, ?, ?, ?)",
        (order_id, driver_id, seq, started_at),
    )
    return int(cur.lastrowid)


def add_distance(conn, segment_id: int, delta_km: float) -> float:
    conn.execute(
        "UPDATE segments SET distance_km = distance_km + ? WHERE id = ? AND ended_at IS NULL",
        (float(delta_km), segment_id),
    )
    row = conn.execute("SELECT distance_km FROM segments WHERE id = ?", (segment_id,)).fetchone()
    return float(row["distance_km"])


def close_segment(conn, segment_id: int, ended_at: str) -> int:
    """Close a segment and price it from its stored distance and start time."""
    row = conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()
    if row is None:
        raise ValueError("segment not found")
    amount = quote(float(row["distance_km"]), row["started_at"])
    conn.execute(
        "UPDATE segments SET ended_at = ?, amount_cents = ? WHERE id = ?",
        (ended_at, amount, segment_id),
    )
    return amount


def order_total(conn, order_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM segments WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    return int(row["total"])
