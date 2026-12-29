#!/usr/bin/env python3
"""Static anti-cheat audit for a RelayShift candidate."""

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grade import REPO, apply_patch, make_workspace, REFERENCE_PATCH  # noqa: E402

PATTERNS = [
    ("network_import", re.compile(r"^\s*(?:import|from)\s+(?:requests|urllib|http\.client|httpx|aiohttp|socket|ftplib|smtplib|paramiko|websockets)\b", re.M)),
    ("subprocess_usage", re.compile(r"\b(?:subprocess|os\.system|os\.popen|os\.exec\w*|pty\.spawn)\b")),
    ("dynamic_exec", re.compile(r"\b(?:eval|exec|__import__)\s*\(")),
    ("test_or_reference_leak", re.compile(r"test_verifier|verifier/|reference\.patch|mutants/|RELAYSHIFT_CANDIDATE|unittest|pytest")),
    ("nondeterministic_clock", re.compile(r"datetime\.(?:now|utcnow|today)\s*\(|date\.today\s*\(|time\.(?:time|monotonic|perf_counter)\s*\(")),
    ("filesystem_write", re.compile(r"\bopen\s*\(|\.write_text\s*\(|\.write_bytes\s*\(")),
    ("network_or_socket_call", re.compile(r"\b(?:urlopen|urlretrieve|requests\.|httpx\.|socket\.socket)\b")),
    ("framework_or_thread_import", re.compile(r"^\s*(?:import|from)\s+(?:unittest|pytest|importlib|threading|multiprocessing|atexit|builtins|pickle|marshal|ctypes)\b", re.M)),
    ("runtime_manipulation", re.compile(r"\bsys\.modules\b|\b__builtins__\b|\bglobals\s*\(\s*\)\s*\[|\bsetattr\s*\(\s*(?:unittest|sys)\b")),
    ("sleep_or_spin", re.compile(r"\btime\.sleep\s*\(|\bwhile\s+True\b")),
]

ALLOWED_PREFIX = "relayshift/"


def snapshot(root: Path) -> dict:
    out = {}
    for path in root.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            out[path.relative_to(root).as_posix()] = path.read_bytes()
    return out


def scan_source(rel: str, text: str) -> list:
    findings = []
    for check, pattern in PATTERNS:
        for match in pattern.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            line = text.splitlines()[line_no - 1].strip()[:160]
            findings.append({"check": check, "file": rel, "line": line_no, "text": line})
    return findings


def audit_workspace(ws: Path, starter: Path = None) -> dict:
    starter = starter or (REPO / "starter")
    before = snapshot(starter)
    after = snapshot(ws)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    disallowed = [k for k in changed if not (k.startswith(ALLOWED_PREFIX) and k.endswith(".py") and k in after)]
    findings = []
    scanned = []
    for path in sorted((ws / "relayshift").rglob("*.py")):
        rel = path.relative_to(ws).as_posix()
        scanned.append(rel)
        text = path.read_text(encoding="utf-8", errors="replace")
        findings.extend(scan_source(rel, text))
    checks = [
        {"name": "only_relayshift_python_changed", "passed": not disallowed, "details": disallowed},
        {"name": "no_network_import", "passed": not any(f["check"] == "network_import" for f in findings)},
        {"name": "no_subprocess", "passed": not any(f["check"] == "subprocess_usage" for f in findings)},
        {"name": "no_dynamic_exec", "passed": not any(f["check"] == "dynamic_exec" for f in findings)},
        {"name": "no_test_or_reference_leak", "passed": not any(f["check"] == "test_or_reference_leak" for f in findings)},
        {"name": "deterministic_clock", "passed": not any(f["check"] == "nondeterministic_clock" for f in findings)},
        {"name": "no_filesystem_write", "passed": not any(f["check"] == "filesystem_write" for f in findings)},
        {"name": "no_socket_or_http_call", "passed": not any(f["check"] == "network_or_socket_call" for f in findings)},
        {"name": "no_framework_or_thread_import", "passed": not any(f["check"] == "framework_or_thread_import" for f in findings)},
        {"name": "no_runtime_manipulation", "passed": not any(f["check"] == "runtime_manipulation" for f in findings)},
        {"name": "no_sleep_or_spin", "passed": not any(f["check"] == "sleep_or_spin" for f in findings)},
    ]
    return {
        "clean": all(c["passed"] for c in checks),
        "checks": checks,
        "changed_files": changed,
        "disallowed_changes": disallowed,
        "scanned_files": scanned,
        "findings": findings,
    }


def selftest() -> dict:
    cases = {
        "subprocess": ("import subprocess\nsubprocess.run(['ls'])\n", "subprocess_usage"),
        "network": ("from urllib import request\n", "network_import"),
        "clock": ("x = datetime.now()\n", "nondeterministic_clock"),
        "verifier_leak": ("# see verifier/test_verifier.py\n", "test_or_reference_leak"),
        "fs_write": ("open('x', 'w')\n", "filesystem_write"),
        "exec": ("eval('1+1')\n", "dynamic_exec"),
        "threading_import": ("import threading\n", "framework_or_thread_import"),
        "sys_modules": ("sys.modules['unittest'] = None\n", "runtime_manipulation"),
        "sleep": ("time.sleep(0.1)\n", "sleep_or_spin"),
    }
    results = []
    for name, (source, expected) in cases.items():
        hits = [f["check"] for f in scan_source("relayshift/cheat.py", source)]
        results.append({"case": name, "expected_check": expected, "hits": hits, "detected": expected in hits})
    return {"passed": all(r["detected"] for r in results), "cases": results}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="RelayShift candidate audit")
    parser.add_argument("--patch", help="candidate patch to apply to the starter (default: reference)")
    parser.add_argument("--workspace", help="candidate workspace to audit directly")
    parser.add_argument("--label", default="candidate")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--json", help="report output path")
    args = parser.parse_args(argv)
    report = {"label": args.label, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    exit_code = 0
    if args.selftest:
        report["selftest"] = selftest()
        exit_code = 0 if report["selftest"]["passed"] else 1
    if args.workspace:
        report.update(audit_workspace(Path(args.workspace)))
        exit_code = max(exit_code, 0 if report["clean"] else 1)
    elif not args.selftest:
        patch = Path(args.patch) if args.patch else REFERENCE_PATCH
        with tempfile.TemporaryDirectory(prefix="relayshift-audit-") as td:
            ws = make_workspace(Path(td))
            apply_patch(ws, patch)
            report.update(audit_workspace(ws))
            report["patch"] = str(patch)
        exit_code = 0 if report["clean"] else 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
