"""Driver shift capacity. Callers own the surrounding transaction."""

from .errors import DispatchError


def reserve(conn, driver_id: int) -> None:
    """Claim one capacity slot on an active driver with room left."""
    cur = conn.execute(
        "UPDATE drivers SET active_orders = active_orders + 1 "
        "WHERE id = ? AND status = 'ACTIVE' AND active_orders < capacity",
        (driver_id,),
    )
    if cur.rowcount != 1:
        raise DispatchError("DRIVER_UNAVAILABLE")


def release(conn, driver_id: int) -> None:
    """Release one previously claimed capacity slot."""
    cur = conn.execute(
        "UPDATE drivers SET active_orders = active_orders - 1 "
        "WHERE id = ? AND active_orders > 0",
        (driver_id,),
    )
    if cur.rowcount != 1:
        raise DispatchError("CAPACITY_INVARIANT")


def remaining(conn, driver_id: int) -> int:
    row = conn.execute(
        "SELECT capacity - active_orders AS room FROM drivers WHERE id = ?",
        (driver_id,),
    ).fetchone()
    return int(row["room"]) if row is not None else 0
