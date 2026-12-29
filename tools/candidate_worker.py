#!/usr/bin/env python3
"""Persistent worker: imports a candidate and executes requested API calls.

Assertions never run here. The parent verifier owns assertions and database
checks; this process only returns observed results or error codes.
"""

import contextlib
import importlib
import json
import os
import sys


def execute(request):
    func = request["func"]
    db_path = request["db"]
    args = request.get("args", [])
    kwargs = request.get("kwargs", {})
    if func == "__replay_outbox_loop":
        iterations = int(args[0])
        from relayshift import reassign
        from relayshift.db import connect as candidate_connect
        conn = candidate_connect(db_path)
        processed_total = 0
        errors = []
        try:
            for i in range(iterations):
                conn.execute("UPDATE outbox SET processed_at = NULL")
                result = reassign.process_outbox(conn, "2026-03-01T10:00:%02dZ" % (i % 60))
                if isinstance(result, dict):
                    processed_total += int(result.get("processed", 0))
        except BaseException as exc:  # noqa: BLE001
            errors.append(type(exc).__name__ + ": " + str(exc))
        finally:
            conn.close()
        return {"iterations": iterations, "processed_total": processed_total, "errors": errors}
    module_name, function_name = func.split(".", 1)
    module = importlib.import_module("relayshift." + module_name)
    function = getattr(module, function_name)
    from relayshift.db import connect as candidate_connect
    conn = candidate_connect(db_path)
    try:
        return function(conn, *args, **kwargs)
    finally:
        try:
            conn.close()
        except BaseException:
            pass


def main() -> int:
    candidate = os.environ.get("RELAYSHIFT_CANDIDATE")
    if candidate:
        sys.path.insert(0, candidate)
    protocol = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        nonce = request.pop("nonce")
        try:
            with contextlib.redirect_stdout(sys.stderr):
                result = execute(request)
            payload = {"ok": True, "nonce": nonce, "result": result}
        except BaseException as exc:  # noqa: BLE001
            payload = {
                "ok": False, "nonce": nonce,
                "error_code": getattr(exc, "code", None),
                "error_type": type(exc).__name__,
                "message": str(exc),
            }
        protocol.write("###CALL###" + json.dumps(payload, ensure_ascii=False, default=str) + "\n")
        protocol.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
