#!/usr/bin/env python3
"""Verify (or refresh) the SHA-256 manifest embedded in provenance.md."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
START = "<!-- MANIFEST-START -->"
END = "<!-- MANIFEST-END -->"
ROOTS = [
    "README.md", "instruction.md", "task.toml", "Dockerfile", "LICENSE", ".gitattributes",
    "milestones.json", "milestones.md", "rubric.json",
    "starter", "solution", "verifier", "tools", "variants", "mutants", "trials",
]
EXCLUDE_NAMES = {"provenance.md"}


def tracked_files():
    files = []
    for root in ROOTS:
        path = REPO / root
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if not child.is_file():
                    continue
                if "__pycache__" in child.parts or child.suffix == ".pyc":
                    continue
                if child.name in EXCLUDE_NAMES:
                    continue
                files.append(child)
    return sorted(set(files), key=lambda p: p.relative_to(REPO).as_posix())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_block() -> str:
    lines = ["```"]
    for path in tracked_files():
        rel = path.relative_to(REPO).as_posix()
        lines.append(f"{sha256(path)}  {rel}")
    lines.append("```")
    return "\n".join(lines)


def update(md_path: Path) -> None:
    text = md_path.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit("manifest markers missing in " + str(md_path))
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    new_text = head + START + "\n" + manifest_block() + "\n" + END + tail
    md_path.write_text(new_text, encoding="utf-8", newline="\n")


def verify(md_path: Path) -> dict:
    text = md_path.read_text(encoding="utf-8")
    if START not in text or END not in text:
        return {"ok": False, "error": "manifest markers missing", "checked": 0}
    block = text.split(START, 1)[1].split(END, 1)[0]
    entries = []
    for line in block.splitlines():
        m = re.match(r"^([0-9a-f]{64})  (.+)$", line.strip())
        if m:
            entries.append((m.group(1), m.group(2)))
    missing, mismatches, checked = [], [], 0
    for digest, rel in entries:
        path = REPO / rel
        if not path.is_file():
            missing.append(rel)
            continue
        checked += 1
        actual = sha256(path)
        if actual != digest:
            mismatches.append({"path": rel, "expected": digest, "actual": actual})
    listed = {rel for _, rel in entries}
    unlisted = []
    for path in tracked_files():
        rel = path.relative_to(REPO).as_posix()
        if rel not in listed:
            unlisted.append(rel)
    ok = not missing and not mismatches and not unlisted and checked > 0
    return {
        "ok": ok, "manifest": str(md_path), "checked": checked,
        "entries": len(entries), "missing": missing, "mismatches": mismatches,
        "unlisted": unlisted,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify provenance manifest")
    parser.add_argument("markdown", nargs="?", default=str(REPO / "provenance.md"))
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    md_path = Path(args.markdown)
    if args.update:
        update(md_path)
    report = verify(md_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
