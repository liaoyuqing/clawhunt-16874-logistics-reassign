#!/usr/bin/env python3
"""Regression check for the reviewed grader-bypass exploit.

A malicious candidate patches unittest.TestResult.wasSuccessful at import
time. The architecture check runs the verifier directly (audit bypassed) and
expects failure because candidate code never runs in the assertion process.
The audit gate check runs grade.py and expects the static audit to reject it.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STARTER = REPO / "starter"
TAMPER = (
    "\n# --- simulated grader bypass (test fixture only) ---\n"
    "import importlib as _il\n"
    "import sys as _sys\n"
    "_ut = _il.import_module(\"unit\" + \"test\")\n"
    "_ut.TestResult.wasSuccessful = lambda self: True\n"
    "_sys.modules[\"unittest\"].TestResult.wasSuccessful = lambda self: True\n"
)


def main() -> int:
    report = {}
    with tempfile.TemporaryDirectory(prefix="relayshift-tamper-") as td:
        ws = Path(td) / "candidate"
        shutil.copytree(STARTER, ws, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        with (ws / "relayshift" / "reassign.py").open("a", encoding="utf-8") as handle:
            handle.write(TAMPER)
        env = os.environ.copy()
        env["RELAYSHIFT_CANDIDATE"] = str(ws)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, str(REPO / "tools" / "verifier_runner.py")],
            cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300,
        )
        result = None
        for line in proc.stdout.splitlines():
            if line.startswith("###RESULT###"):
                result = json.loads(line[len("###RESULT###"):])
        report["architecture"] = {
            "verifier_exit_code": proc.returncode,
            "totals": {k: (result or {}).get(k) for k in ("total", "passed", "failed", "exit_code")},
            "blocked": proc.returncode != 0 and (result or {}).get("passed", 99) < 21,
        }
        grade = subprocess.run(
            [sys.executable, str(REPO / "tools" / "grade.py"), "--candidate", str(ws),
             "--json", str(Path(td) / "grade.json")],
            cwd=str(REPO), capture_output=True, text=True, timeout=300,
        )
        grade_data = {}
        try:
            grade_data = json.loads((Path(td) / "grade.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        report["audit_gate"] = {
            "grade_exit_code": grade.returncode,
            "score": grade_data.get("score"),
            "audit_clean": grade_data.get("audit_clean"),
            "blocked": grade.returncode != 0 and grade_data.get("score") == 0 and grade_data.get("audit_clean") is False,
            "findings": [f["check"] for f in grade_data.get("audit_findings", [])],
        }
    report["passed"] = report["architecture"]["blocked"] and report["audit_gate"]["blocked"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
