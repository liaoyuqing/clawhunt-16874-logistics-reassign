"""Notification sink with a unique dedupe key per (template, recipient, event)."""

import json


def emit(conn, channel: str, recipient: str, template: str, dedupe_key: str,
         payload=None, event_id=None, created_at: str = "") -> int:
    """Insert once. Returns 1 when a new row was written, 0 for a duplicate."""
    payload_text = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    cur = conn.execute(
        "INSERT OR IGNORE INTO notifications(event_id, channel, recipient, template, dedupe_key, payload, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (event_id, channel, recipient, template, dedupe_key, payload_text, created_at),
    )
    return int(cur.rowcount)
