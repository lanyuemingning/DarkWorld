#!/usr/bin/env python3
"""Portable offline resource inventory (Python 3.9+, standard library only).

scan: reread manifest-listed local files; compare: compare two scan reports.
Exit 0: complete/passed; 1: incomplete/acceptance failed; 2: input/output error.
No network access, credentials, decryption, original project or fixed application.
"""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

MANIFEST_SCHEMA = "cdn-manifest/v1"
REPORT_SCHEMA = "cdn-inventory/v1"
SCOPE = "manifest-files-size-sha256-only"
HASH = re.compile(r"[0-9a-f]{64}\Z")
IDENTITY = ("path", "size", "sha256", "type")
STATUSES = {"verified", "missing", "invalid"}


def configure_console():
    if sys.platform == "win32":
        for name in ("stdout", "stderr"):
            stream = getattr(sys, name)
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
            elif hasattr(stream, "buffer"):
                setattr(sys, name, io.TextIOWrapper(stream.buffer, encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def read_json(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream, object_pairs_hook=unique_object)


def valid_path(value):
    require(isinstance(value, str) and value, "Missing path")
    require(not any(c in value for c in '\\:<>"|?*')
            and not any(ord(c) < 32 or ord(c) == 127 for c in value), "Unsafe path")
    parts = value.split("/")
    devices = {"con", "prn", "aux", "nul", "conin$", "conout$"}
    devices.update(prefix + str(i) for prefix in ("com", "lpt") for i in range(1, 10))
    devices.update(prefix + i for prefix in ("com", "lpt") for i in "¹²³")
    require(all(p and p not in {".", ".."} and not p.endswith((" ", "."))
                and p.split(".")[0].rstrip(" ").casefold() not in devices for p in parts),
            "Unsafe portable path")
    return unicodedata.normalize("NFC", value).casefold()


def normalize_files(rows, report=False):
    require(isinstance(rows, list) and rows, "Files must be a nonempty array")
    result, normalized = {}, set()
    for row in rows:
        require(isinstance(row, dict), "Invalid file row")
        allowed = set(IDENTITY) | ({"status", "actual_size", "actual_sha256"} if report else set())
        require(set(row) == allowed, "Unsupported file fields")
        key = valid_path(row.get("path"))
        require(key not in normalized, "Duplicate/colliding path")
        normalized.add(key)
        require(type(row.get("size")) is int and row["size"] >= 0, "Invalid size")
        require(isinstance(row.get("sha256"), str) and HASH.fullmatch(row["sha256"]),
                "Invalid SHA-256")
        require(isinstance(row.get("type"), str) and row["type"], "Missing resource type")
        if report:
            require(isinstance(row.get("status"), str) and row["status"] in STATUSES,
                    "Invalid status")
            size, digest = row.get("actual_size"), row.get("actual_sha256")
            require(size is None or (type(size) is int and size >= 0), "Invalid actual size")
            require(digest is None or (isinstance(digest, str) and HASH.fullmatch(digest)),
                    "Invalid actual SHA-256")
            matches = size == row["size"] and digest == row["sha256"]
            if row["status"] == "verified":
                require(matches, "Inconsistent verified row")
            elif row["status"] == "missing":
                require(size is None and digest is None, "Inconsistent missing row")
            else:
                require(not matches, "Inconsistent invalid row")
        result[row["path"]] = row.copy()
    for key in normalized:
        parts = key.split("/")
        require(not any("/".join(parts[:i]) in normalized for i in range(1, len(parts))),
                "File/directory prefix collision")
    return result


def manifest_id(target, entries):
    normalized = {"schema": MANIFEST_SCHEMA, "target": target,
                  "files": [{k: entries[p][k] for k in IDENTITY} for p in sorted(entries)]}
    data = json.dumps(normalized, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def load_manifest(path):
    doc = read_json(path)
    require(isinstance(doc, dict) and set(doc) == {"schema", "target", "files"},
            "Unsupported manifest fields")
    require(doc["schema"] == MANIFEST_SCHEMA, "Unsupported manifest schema")
    require(isinstance(doc["target"], str) and doc["target"], "Missing target identity")
    entries = normalize_files(doc["files"])
    return doc["target"], entries


def linked(info):
    # Windows junctions and other reparse points must not bypass link rejection.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def check_parents(path):
    for parent in reversed((path,) + tuple(path.parents)):
        info = parent.lstat()
        require(not linked(info) and stat.S_ISDIR(info.st_mode), "Linked/invalid directory")


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def inspect_file(root, row):
    candidate = root.joinpath(*row["path"].split("/"))
    current = root
    try:
        for part in row["path"].split("/")[:-1]:
            current = current / part
            info = current.lstat()
            if linked(info) or not stat.S_ISDIR(info.st_mode):
                return "invalid", None, None
        before = candidate.lstat()
        if linked(before) or not stat.S_ISREG(before.st_mode):
            return "invalid", None, None
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(candidate, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or fingerprint(before) != fingerprint(opened):
                return "invalid", None, None
            digest = hashlib.sha256()
            count = 0
            while True:
                block = stream.read(1024 * 1024)
                if not block:
                    break
                count += len(block)
                digest.update(block)
            after = os.fstat(stream.fileno())
        # Detect normal concurrent changes; run on a quiescent, trusted workspace.
        check_parents(candidate.parent)
        final = candidate.lstat()
        if linked(final) or fingerprint(before) != fingerprint(after) or fingerprint(after) != fingerprint(final):
            return "invalid", None, None
        sha256 = digest.hexdigest()
        state = "verified" if count == row["size"] and sha256 == row["sha256"] else "invalid"
        return state, count, sha256
    except FileNotFoundError:
        return "missing", None, None
    except (OSError, ValueError):
        return "invalid", None, None


def scan(manifest, resources):
    target, entries = load_manifest(manifest)
    root = Path(os.path.abspath(resources))
    check_parents(root)
    rows = []
    for path in sorted(entries):
        row = entries[path].copy()
        state, size, digest = inspect_file(root, row)
        row.update(status=state, actual_size=size, actual_sha256=digest)
        rows.append(row)
    counts = dict(sorted(Counter(row["status"] for row in rows).items()))
    ok = counts.get("verified", 0) == len(rows)
    return {"schema": REPORT_SCHEMA, "target": target, "scope": SCOPE,
            "manifest_id": manifest_id(target, entries), "files": rows,
            "summary": {"ok": ok, "total": len(rows), "counts": counts}}, ok


def load_report(path):
    doc = read_json(path)
    require(isinstance(doc, dict) and doc.get("schema") == REPORT_SCHEMA
            and doc.get("scope") == SCOPE, "Unsupported report schema/scope")
    require(isinstance(doc.get("target"), str) and doc["target"], "Missing report target")
    entries = normalize_files(doc.get("files"), report=True)
    require(doc.get("manifest_id") == manifest_id(doc["target"], entries),
            "Inconsistent manifest identity")
    return doc, entries


def compare(baseline_path, final_path):
    baseline, old = load_report(baseline_path)
    final, new = load_report(final_path)
    require(baseline["target"] == final["target"]
            and baseline["manifest_id"] == final["manifest_id"], "Manifest identity changed")
    require(old.keys() == new.keys() and all(
        tuple(old[p][k] for k in IDENTITY) == tuple(new[p][k] for k in IDENTITY) for p in old),
        "Manifest entries changed")
    original = {p for p in old if old[p]["status"] == "verified"}
    pending = set(old) - original
    added = {p for p in pending if new[p]["status"] == "verified"}
    unchanged = {p for p in original if new[p]["status"] == "verified"
                 and old[p]["actual_size"] == new[p]["actual_size"]
                 and old[p]["actual_sha256"] == new[p]["actual_sha256"]}
    remaining = {p for p in new if new[p]["status"] != "verified"}
    checks = {"baseline_verified_unchanged": unchanged == original,
              "all_original_pending_verified": pending == added,
              "final_all_verified": not remaining}
    report = {"schema": "cdn-comparison/v1", "scope": "reports-only; no media reread or ledger validation",
              "ok": all(checks.values()), "target": final["target"],
              "manifest_id": final["manifest_id"], "baseline_verified": len(original),
              "baseline_pending": len(pending), "baseline_unchanged": len(unchanged),
              "newly_verified": len(added), "newly_verified_bytes": sum(new[p]["size"] for p in added),
              "newly_verified_by_type": dict(sorted(Counter(new[p]["type"] for p in added).items())),
              "final_total": len(new), "final_verified": len(new) - len(remaining),
              "final_unverified": len(remaining), "checks": checks}
    return report, report["ok"]


def main():
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scanner = commands.add_parser("scan")
    scanner.add_argument("--manifest", type=Path, required=True)
    scanner.add_argument("--resources", type=Path, required=True)
    scanner.add_argument("--output", type=Path, required=True)
    comparer = commands.add_parser("compare")
    comparer.add_argument("--baseline", type=Path, required=True)
    comparer.add_argument("--final", type=Path, required=True)
    comparer.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "scan":
            report, ok = scan(args.manifest, args.resources)
        else:
            report, ok = compare(args.baseline, args.final)
        text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        print(json.dumps(report.get("summary", {k: v for k, v in report.items() if k != "files"}),
                         ensure_ascii=False))
        return 0 if ok else 1
    except (OSError, ValueError, RecursionError):
        print("输入/输出错误：检查格式、路径安全、资源根目录及输出是否已存在。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
