#!/usr/bin/env python3
"""RelayShift grading harness.

Modes:
  --quick                 environment reproducibility + baseline tests
  --empty                 unmodified starter (must fail, score 0)
  --solution [PATCH]      apply a candidate patch to the starter (default reference)
  --trial DIR             apply DIR/candidate.patch
  --candidate DIR         use DIR as the candidate workspace
"""

import argparse
import compileall
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STARTER = REPO / "starter"
VERIFIER = REPO / "verifier"
REFERENCE_PATCH = REPO / "solution" / "reference.patch"
REQUIRED_FILES = [
    "README.md", "instruction.md", "task.toml", "Dockerfile", "provenance.md",
    "milestones.json", "rubric.json", "starter/relayshift/reassign.py",
    "solution/reference.patch", "verifier/test_verifier.py",
    "tools/grade.py", "tools/mutate.py", "tools/audit.py", "tools/candidate_worker.py",
    "tools/verifier_runner.py", "tools/anti_tamper_check.py", "verifier/harness.py",
]


def make_workspace(tmp: Path) -> Path:
    ws = tmp / "candidate"
    shutil.copytree(STARTER, ws, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return ws


def apply_patch(ws: Path, patch: Path) -> None:
    patch = Path(patch)
    if not patch.is_file():
        raise SystemExit(f"patch not found: {patch}")
    proc = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "-p1", str(patch.resolve())],
        cwd=str(ws), capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"patch apply failed ({proc.returncode}): {proc.stderr.strip()}")


def run_verifier(ws: Path, timeout: int = 900) -> dict:
    env = os.environ.copy()
    env["RELAYSHIFT_CANDIDATE"] = str(ws.resolve())
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, str(REPO / "tools" / "verifier_runner.py")]
    started = time.time()
    proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                          timeout=timeout)
    elapsed = round(time.time() - started, 3)
    output = (proc.stdout or "") + (proc.stderr or "")
    data = None
    for line in output.splitlines():
        if line.startswith("###RESULT###"):
            data = json.loads(line[len("###RESULT###"):])
    if data is None:
        raise SystemExit("verifier runner did not produce a result line\n" + output)
    tests = data["tests"]
    return {
        "exit_code": data["exit_code"],
        "passed": data["passed"],
        "failed": data["failed"],
        "tests": tests,
        "score": 100 if data["exit_code"] == 0 else 0,
        "passed_all": data["exit_code"] == 0,
        "duration_seconds": elapsed,
        "output": output,
    }


def run_baseline() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(STARTER)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(STARTER / "tests"), "-p", "test_*.py", "-v"],
        cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300,
    )
    return {"exit_code": proc.returncode, "output": (proc.stdout or "") + (proc.stderr or "")}


def quick_check() -> dict:
    errors = []
    missing = [f for f in REQUIRED_FILES if not (REPO / f).is_file()]
    if missing:
        errors.append("missing files: " + ", ".join(missing))
    if sys.version_info < (3, 11):
        errors.append(f"python >= 3.11 required, got {sys.version}" )
    compiled = True
    for target in (STARTER, VERIFIER, REPO / "tools"):
        if not compileall.compile_dir(str(target), quiet=1, force=True):
            compiled = False
    if not compiled:
        errors.append("compileall failed")
    baseline = run_baseline()
    if baseline["exit_code"] != 0:
        errors.append(f"starter baseline tests failed (exit {baseline['exit_code']})")
    return {
        "mode": "quick",
        "env_reproducible": not errors,
        "errors": errors,
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(),
        "baseline_exit_code": baseline["exit_code"],
        "baseline_output": baseline["output"],
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="RelayShift grader")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--quick", action="store_true")
    group.add_argument("--empty", action="store_true")
    group.add_argument("--solution", nargs="?", const=str(REFERENCE_PATCH))
    group.add_argument("--trial", metavar="DIR")
    group.add_argument("--candidate", metavar="DIR")
    parser.add_argument("--json", metavar="PATH")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args(argv)

    started = time.time()
    if args.quick:
        report = quick_check()
        report["duration_seconds"] = round(time.time() - started, 3)
        print(json.dumps({k: v for k, v in report.items() if k != "baseline_output"}, ensure_ascii=False, indent=2))
        print("--- baseline ---")
        print(report["baseline_output"])
        if args.json:
            Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if report["env_reproducible"] else 1

    with tempfile.TemporaryDirectory(prefix="relayshift-grade-") as td:
        tmp = Path(td)
        mode = "empty" if args.empty else ("candidate" if args.candidate else ("trial" if args.trial else "solution"))
        if args.candidate:
            src = Path(args.candidate)
            if not src.is_dir():
                raise SystemExit(f"candidate dir not found: {src}")
            ws = tmp / "candidate"
            shutil.copytree(src, ws, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            ws = make_workspace(tmp)
        patch_path = None
        if args.empty:
            pass
        elif args.solution:
            patch_path = Path(args.solution)
            apply_patch(ws, patch_path)
        elif args.trial:
            patch_path = Path(args.trial) / "candidate.patch"
            apply_patch(ws, patch_path)
        audit_out = tmp / "audit.json"
        audit_proc = subprocess.run(
            [sys.executable, str(REPO / "tools" / "audit.py"), "--workspace", str(ws),
             "--json", str(audit_out)],
            cwd=str(REPO), capture_output=True, text=True, timeout=180,
        )
        try:
            audit_data = json.loads(audit_out.read_text(encoding="utf-8"))
        except Exception:
            audit_data = {}
        audit_clean = audit_proc.returncode == 0 and audit_data.get("clean") is True
        base = {
            "mode": mode,
            "candidate": str(patch_path if patch_path else (args.candidate or "starter")),
            "audit_clean": audit_clean,
            "audit_findings": audit_data.get("findings", []),
            "audit_disallowed_changes": audit_data.get("disallowed_changes", []),
            "duration_seconds": round(time.time() - started, 3),
            "python": sys.version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if not audit_clean:
            report = dict(base)
            report.update({
                "score": 0, "passed_all": False, "exit_code": 1, "passed": 0, "failed": 0,
                "tests": [], "test_exit_code": None, "test_duration_seconds": None,
                "error": "static anti-cheat audit failed; verifier was not run",
            })
            print(json.dumps(report, ensure_ascii=False, indent=2))
            print("--- audit output ---")
            print((audit_proc.stdout or "") + (audit_proc.stderr or ""))
            if args.json:
                Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            return 1
        verifier = run_verifier(ws, timeout=args.timeout)
        report = dict(base)
        report.update({
            "score": verifier["score"],
            "passed_all": verifier["passed_all"],
            "exit_code": verifier["exit_code"],
            "passed": verifier["passed"],
            "failed": verifier["failed"],
            "tests": verifier["tests"],
            "test_exit_code": verifier["exit_code"],
            "test_duration_seconds": verifier["duration_seconds"],
            "duration_seconds": round(time.time() - started, 3),
        })
        if args.trial:
            report["verified"] = verifier["passed_all"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("--- test output ---")
        print(verifier["output"])
        if args.json:
            full = dict(report)
            full["test_output"] = verifier["output"]
            Path(args.json).write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if verifier["passed_all"] else 1


if __name__ == "__main__":
    sys.exit(main())
