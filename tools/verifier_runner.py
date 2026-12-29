#!/usr/bin/env python3
"""Run the hidden verifier suite and emit one machine-readable result line."""

import importlib.util
import io
import json
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VERIFIER = REPO / "verifier" / "test_verifier.py"


def flatten(suite):
    tests = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            tests.extend(flatten(item))
        else:
            tests.append(item)
    return tests


def main() -> int:
    spec = importlib.util.spec_from_file_location("relayshift_verifier", VERIFIER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite = unittest.TestLoader().loadTestsFromModule(module)
    all_tests = flatten(suite)
    stream = io.StringIO()
    started = time.time()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    elapsed = round(time.time() - started, 3)
    failed_ids = {t.id() for t, _ in list(result.failures) + list(result.errors)}
    tests = [
        {"name": t._testMethodName, "result": "failed" if t.id() in failed_ids else "ok"}
        for t in all_tests
    ]
    payload = {
        "exit_code": 0 if result.wasSuccessful() else 1,
        "total": len(all_tests),
        "passed": sum(1 for t in tests if t["result"] == "ok"),
        "failed": sum(1 for t in tests if t["result"] != "ok"),
        "tests": tests,
        "duration_seconds": elapsed,
    }
    sys.stdout.write(stream.getvalue())
    sys.stdout.write("\n###RESULT###" + json.dumps(payload, ensure_ascii=False) + "\n")
    return payload["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
