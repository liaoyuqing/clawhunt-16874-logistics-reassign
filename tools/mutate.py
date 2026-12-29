#!/usr/bin/env python3
"""Mutation testing: 8 hand-designed semantic mutations of the reference solution."""

import argparse
import difflib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grade import REPO, apply_patch, make_workspace, run_verifier, REFERENCE_PATCH  # noqa: E402

MUTATIONS = [
    {
        "id": "M01_no_release_old",
        "name": "old driver capacity is never released",
        "file": "relayshift/reassign.py",
        "old": "        shifts.release(conn, old_driver_id)\n",
        "new": "        pass  # M01: old driver capacity is never released\n",
    },
    {
        "id": "M02_duplicate_charge",
        "name": "old segment is charged twice on reassignment",
        "file": "relayshift/reassign.py",
        "old": (
            "        seq_row = conn.execute(\n"
            "            \"SELECT COALESCE(MAX(seq), 0) AS m FROM segments WHERE order_id = ?\", (order_id,)\n"
            "        ).fetchone()\n"
            "        new_seq = int(seq_row[\"m\"]) + 1\n"
            "        new_segment_id = billing.open_segment(conn, order_id, new_driver_id, new_seq, now)\n"
        ),
        "new": (
            "        seq_row = conn.execute(\n"
            "            \"SELECT COALESCE(MAX(seq), 0) AS m FROM segments WHERE order_id = ?\", (order_id,)\n"
            "        ).fetchone()\n"
            "        new_seq = int(seq_row[\"m\"]) + 1\n"
            "        dup_id = billing.open_segment(conn, order_id, old_driver_id, new_seq, now)\n"
            "        billing.close_segment(conn, dup_id, now)\n"
            "        new_segment_id = billing.open_segment(conn, order_id, new_driver_id, new_seq + 1, now)\n"
        ),
    },
    {
        "id": "M03_no_version_check",
        "name": "optimistic version check removed so two concurrent reassigns both succeed",
        "file": "relayshift/reassign.py",
        "old": (
            "        if int(order[\"version\"]) != int(expected_version):\n"
            "            raise ReassignError(\"VERSION_CONFLICT\")\n"
        ),
        "new": "        # M03: optimistic version check removed\n",
    },
    {
        "id": "M04_cancel_orphan",
        "name": "cancel leaves the driver attached to a cancelled order",
        "file": "relayshift/dispatch.py",
        "old": "            \"UPDATE orders SET status = 'CANCELLED', driver_id = NULL, version = version + 1 WHERE id = ?\",\n",
        "new": "            \"UPDATE orders SET status = 'CANCELLED', version = version + 1 WHERE id = ?\",\n",
    },
    {
        "id": "M05_notify_twice",
        "name": "outbox consumer dedupe keys include wall-clock processing time so replays duplicate notifications",
        "file": "relayshift/reassign.py",
        "old": (
            "            dedupe_driver = f\"reassign:{ev['event_id']}:driver:{payload['old_driver_id']}\"\n"
            "            dedupe_customer = f\"reassign:{ev['event_id']}:customer:{payload['customer_id']}\"\n"
        ),
        "new": (
            "            dedupe_driver = f\"reassign:{ev['event_id']}:driver:{payload['old_driver_id']}:{now}\"\n"
            "            dedupe_customer = f\"reassign:{ev['event_id']}:customer:{payload['customer_id']}:{now}\"\n"
        ),
    },
    {
        "id": "M06_reset_sla",
        "name": "reassignment resets sla_first_assigned_at to the reassignment time",
        "file": "relayshift/reassign.py",
        "old": (
            "        conn.execute(\n"
            "            \"UPDATE orders SET driver_id = ?, status = 'REASSIGNED', version = ?, \"\n"
            "            \"reassign_count = reassign_count + 1 WHERE id = ?\",\n"
            "            (new_driver_id, new_version, order_id),\n"
            "        )\n"
        ),
        "new": (
            "        conn.execute(\n"
            "            \"UPDATE orders SET driver_id = ?, status = 'REASSIGNED', version = ?, \"\n"
            "            \"reassign_count = reassign_count + 1, sla_first_assigned_at = ? WHERE id = ?\",\n"
            "            (new_driver_id, new_version, now, order_id),\n"
            "        )\n"
        ),
    },
    {
        "id": "M07_no_limit",
        "name": "reassignment cap is not enforced",
        "file": "relayshift/reassign.py",
        "old": (
            "        if int(order[\"reassign_count\"]) >= MAX_REASSIGN:\n"
            "            raise ReassignError(\"REASSIGN_LIMIT\")\n"
        ),
        "new": "        if False:  # M07: reassignment cap not enforced\n            raise ReassignError(\"REASSIGN_LIMIT\")\n",
    },
    {
        "id": "M08_no_audit",
        "name": "audit consumer drops the reassignment action and old driver",
        "file": "relayshift/reassign.py",
        "old": (
            "                    payload[\"order_id\"], \"reassign\", payload[\"actor\"], payload[\"old_driver_id\"],\n"
        ),
        "new": (
            "                    payload[\"order_id\"], \"reassign-skipped\", payload[\"actor\"], None,\n"
        ),
    },
]


def apply_mutation(ws: Path, mutation: dict) -> None:
    path = ws / mutation["file"]
    text = path.read_text(encoding="utf-8")
    occurrences = text.count(mutation["old"])
    if occurrences != 1:
        raise SystemExit(f"{mutation['id']}: expected 1 match in {mutation['file']}, found {occurrences}")
    path.write_text(text.replace(mutation["old"], mutation["new"]), encoding="utf-8", newline="\n")


def diff_patch(ref_ws: Path, mut_ws: Path, rel: str) -> str:
    a = (ref_ws / rel).read_text(encoding="utf-8").splitlines()
    b = (mut_ws / rel).read_text(encoding="utf-8").splitlines()
    return "\n".join(difflib.unified_diff(a, b, fromfile="a/" + rel, tofile="b/" + rel, lineterm="")) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run RelayShift mutation tests")
    parser.add_argument("--write", action="store_true", help="write mutants/ patches and evidence/ac3-mutants.json")
    parser.add_argument("--only", help="comma separated mutation ids")
    parser.add_argument("--json", help="report output path")
    args = parser.parse_args(argv)
    selected = MUTATIONS
    if args.only:
        wanted = set(args.only.split(","))
        selected = [m for m in MUTATIONS if m["id"] in wanted]
    mutants_dir = REPO / "mutants"
    if args.write:
        mutants_dir.mkdir(parents=True, exist_ok=True)
    report = {"started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "total": len(selected), "killed": 0, "mutants": []}
    with tempfile.TemporaryDirectory(prefix="relayshift-mutants-") as td:
        tmp = Path(td)
        ref_ws = make_workspace(tmp)
        apply_patch(ref_ws, REFERENCE_PATCH)
        for mutation in selected:
            mut_ws = tmp / ("mut_" + mutation["id"])
            shutil.copytree(ref_ws, mut_ws)
            apply_mutation(mut_ws, mutation)
            result = run_verifier(mut_ws)
            killed = not result["passed_all"]
            failed_tests = [t["name"] for t in result["tests"] if t["result"] != "ok"]
            entry = {
                "id": mutation["id"],
                "name": mutation["name"],
                "file": mutation["file"],
                "killed": killed,
                "score": result["score"],
                "tests_passed": result["passed"],
                "tests_failed": result["failed"],
                "killed_by": failed_tests,
                "duration_seconds": result["duration_seconds"],
            }
            if args.write:
                patch_text = diff_patch(ref_ws, mut_ws, mutation["file"])
                (mutants_dir / (mutation["id"] + ".patch")).write_text(patch_text, encoding="utf-8", newline="\n")
                # verify the saved patch replays onto a clean reference workspace
                check_ws = tmp / ("check_" + mutation["id"])
                shutil.copytree(ref_ws, check_ws)
                apply_patch(check_ws, mutants_dir / (mutation["id"] + ".patch"))
                entry["patch"] = "mutants/" + mutation["id"] + ".patch"
                entry["patch_replays"] = (check_ws / mutation["file"]).read_bytes() == (mut_ws / mutation["file"]).read_bytes()
            if killed:
                report["killed"] += 1
            report["mutants"].append(entry)
            print(f"{mutation['id']}: {'KILLED' if killed else 'SURVIVED'} by {failed_tests or 'nothing'}")
    report["survived"] = report["total"] - report["killed"]
    report["all_killed"] = report["killed"] == report["total"] and report["total"] > 0
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if args.write:
        (REPO / "evidence").mkdir(exist_ok=True)
        (REPO / "evidence" / "ac3-mutants.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        (mutants_dir / "mutants.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"total": report["total"], "killed": report["killed"], "survived": report["survived"], "all_killed": report["all_killed"]}, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["all_killed"] else 1


if __name__ == "__main__":
    sys.exit(main())
