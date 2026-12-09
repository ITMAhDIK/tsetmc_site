#!/usr/bin/env python3
"""Read-only runtime identity audit for Sector Index source, Sidecar and staging DBs.

Run independently on the host and inside each relevant application container.
The tool never creates a database, migrates a schema, changes journal mode,
checkpoints WAL, or reads secret environment variables.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SAFE_PATH_ENV = {
    "MARKET_SOURCE_DB_PATH",
    "MARKET_DATA_SOURCE_DB_PATH",
    "MARKET_DATA_SIDECAR_PATH",
    "OWNERSHIP_SOURCE_DB_PATH",
    "OWNERSHIP_SIDECAR_PATH",
    "PORTFOLIO_SOURCE_DB_PATH",
    "PORTFOLIO_SIDECAR_PATH",
    "SCREENER_SIDECAR_PATH",
}
EXPECTED_TABLES = {"sector_indices", "sector_index_daily"}


def _decode_mount(value: str) -> str:
    return (value.replace("\\040", " ").replace("\\011", "\t")
                 .replace("\\012", "\n").replace("\\134", "\\"))


def _mount_for(path: Path) -> dict[str, str] | None:
    target = str(path)
    best = None
    try:
        lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            left, right = line.split(" - ", 1)
            fields = left.split()
            tail = right.split()
            mountpoint = _decode_mount(fields[4])
            if target == mountpoint or target.startswith(mountpoint.rstrip("/") + "/"):
                if best is None or len(mountpoint) > len(best["mountpoint"]):
                    best = {
                        "mount_id": fields[0],
                        "parent_id": fields[1],
                        "major_minor": fields[2],
                        "root": _decode_mount(fields[3]),
                        "mountpoint": mountpoint,
                        "filesystem": tail[0] if tail else "",
                        "source": _decode_mount(tail[1]) if len(tail) > 1 else "",
                    }
        except (IndexError, ValueError):
            continue
    return best


def _processes() -> list[dict[str, Any]]:
    """Capture only process identity and DB path arguments, never raw argv."""
    found: list[dict[str, Any]] = []
    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
            argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        except OSError:
            continue
        joined = " ".join(argv)
        role = None
        if "server.py" in joined:
            role = "site_api_process"
        elif "site_api.refresh_worker" in joined:
            role = "site_refresh_worker"
        elif "sector_index" in joined or "sector-index" in joined:
            role = "possible_sector_index_worker"
        if role is None:
            continue
        database_args: dict[str, str] = {}
        for flag, key in (("--db", "source_db"), ("--sidecar", "sidecar_db"),
                          ("--source-db", "source_db"), ("--database", "database")):
            for index, item in enumerate(argv[:-1]):
                if item == flag and not argv[index + 1].startswith("-"):
                    database_args[key] = argv[index + 1]
        try:
            name = (entry / "comm").read_text(encoding="utf-8").strip()
        except OSError:
            name = ""
        found.append({
            "pid": int(entry.name),
            "process_name": name,
            "role": role,
            "database_arguments": database_args,
        })
    return sorted(found, key=lambda row: (row["role"], row["pid"]))


def _safe_environment() -> dict[str, str]:
    result = {}
    for key in sorted(SAFE_PATH_ENV):
        value = os.environ.get(key)
        if value:
            result[key] = value
    return result


def _file_identity(path_text: str) -> dict[str, Any]:
    raw = str(path_text or "").strip()
    if not raw:
        return {"status": "missing_path"}
    path = Path(raw).expanduser()
    try:
        resolved = path.resolve(strict=True)
        st = resolved.stat()
    except OSError as exc:
        return {"status": "not_found", "provided_path": raw, "error": str(exc)}
    result: dict[str, Any] = {
        "status": "present",
        "provided_path": raw,
        "resolved_path": str(resolved),
        "is_file": resolved.is_file(),
        "device": int(st.st_dev),
        "inode": int(st.st_ino),
        "size_bytes": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "physical_identity": f"{int(st.st_dev)}:{int(st.st_ino)}",
        "mount": _mount_for(resolved),
    }
    for suffix in ("-wal", "-shm"):
        side = Path(str(resolved) + suffix)
        try:
            wal_stat = side.stat()
            result["sidecars" + suffix] = {
                "present": True, "size_bytes": int(wal_stat.st_size),
                "device": int(wal_stat.st_dev), "inode": int(wal_stat.st_ino),
            }
        except FileNotFoundError:
            result["sidecars" + suffix] = {"present": False}
        except OSError as exc:
            result["sidecars" + suffix] = {"present": None, "error": str(exc)}
    if not resolved.is_file():
        result["status"] = "not_a_file"
        return result
    connection = None
    try:
        uri = resolved.as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        db_list = [dict(row) for row in connection.execute("PRAGMA database_list")]
        tables = sorted(str(row[0]) for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ))
        result["sqlite"] = {
            "database_list": db_list,
            "journal_mode": str(connection.execute("PRAGMA journal_mode").fetchone()[0]),
            "page_count": int(connection.execute("PRAGMA page_count").fetchone()[0]),
            "page_size": int(connection.execute("PRAGMA page_size").fetchone()[0]),
            "freelist_count": int(connection.execute("PRAGMA freelist_count").fetchone()[0]),
            "user_version": int(connection.execute("PRAGMA user_version").fetchone()[0]),
            "query_only": int(connection.execute("PRAGMA query_only").fetchone()[0]),
            "table_count": len(tables),
            "tables": tables,
            "sector_index_tables": sorted(EXPECTED_TABLES.intersection(tables)),
            "sector_index_schema_ready": EXPECTED_TABLES.issubset(tables),
        }
    except sqlite3.Error as exc:
        result["sqlite_error"] = str(exc)
        result["status"] = "sqlite_unreadable"
    finally:
        if connection is not None:
            connection.close()
    return result


def _parse_database(value: str) -> tuple[str, str]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("--database must be ROLE=PATH")
    role, path = value.split("=", 1)
    role, path = role.strip(), path.strip()
    if not role or not path:
        raise argparse.ArgumentTypeError("--database must be ROLE=PATH")
    return role, path


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Sector Index Runtime Database Identity Audit",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Hostname: {report['hostname']}",
        f"- Runtime: {report['runtime_context']}",
        f"- Overall status: **{report['status']}**",
        "",
        "## Database files",
        "",
        "| Role | Status | Resolved path | Device:inode | Journal | Sector schema |",
        "|---|---|---|---|---|---|",
    ]
    for role, item in report["databases"].items():
        sql = item.get("sqlite", {})
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            role, item.get("status"), item.get("resolved_path", "—"),
            item.get("physical_identity", "—"), sql.get("journal_mode", "—"),
            sql.get("sector_index_schema_ready", "—"),
        ))
    lines.extend(["", "## Physical identity comparisons", "",
                  "| First role | Second role | Same physical file |", "|---|---|---|"])
    for pair in report["identity_comparisons"]:
        lines.append("| %s | %s | %s |" % (
            pair["left_role"], pair["right_role"], pair["same_physical_file"]
        ))
    lines.extend(["", "## Runtime processes", ""])
    if report["processes"]:
        for process in report["processes"]:
            lines.append(
                "- PID %s — %s (%s): %s" % (
                    process["pid"], process["process_name"], process["role"],
                    json.dumps(process["database_arguments"], ensure_ascii=False, sort_keys=True),
                )
            )
    else:
        lines.append("- No matching API/refresh/index process was visible in this runtime.")
    lines.extend([
        "", "## Interpretation",
        "",
        "- Device/inode comparisons are valid only for files visible in the same host namespace.",
        "- Run the tool separately on the Docker host and inside the relevant containers; compare the sanitized JSON reports.",
        "- Matching basenames are not evidence of matching database identity.",
        "- A configured path or Compose declaration is not proof that a running process uses that path.",
        "- This tool is read-only. It does not run integrity checks, checkpoint WAL, or modify SQLite.",
        "",
    ])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", action="append", required=True, type=_parse_database,
                        metavar="ROLE=PATH", help="explicit DB path; repeat for each role")
    parser.add_argument("--output-json", required=True, help="new JSON report path; must not exist")
    parser.add_argument("--output-md", required=True, help="new Markdown report path; must not exist")
    parser.add_argument("--runtime-context", default="unspecified",
                        help="operator label such as host, market-api, refresh-worker")
    args = parser.parse_args(argv)
    roles = [role for role, _ in args.database]
    if len(roles) != len(set(roles)):
        parser.error("database roles must be unique")
    json_path, md_path = Path(args.output_json).expanduser().absolute(), Path(args.output_md).expanduser().absolute()
    if json_path == md_path:
        parser.error("JSON and Markdown report paths must be different")
    for output in (json_path, md_path):
        if output.exists():
            parser.error(f"refusing to overwrite existing output: {output}")
        if not output.parent.is_dir():
            parser.error(f"output directory does not exist: {output.parent}")

    databases = {role: _file_identity(path) for role, path in args.database}
    comparisons = []
    for index, left in enumerate(roles):
        for right in roles[index + 1:]:
            a, b = databases[left], databases[right]
            same = (
                a.get("status") == "present" and b.get("status") == "present"
                and a.get("physical_identity") == b.get("physical_identity")
            )
            comparisons.append({
                "left_role": left, "right_role": right,
                "same_physical_file": same,
                "comparable": bool(a.get("physical_identity") and b.get("physical_identity")),
            })
    processes = _processes()
    issues = []
    for role, item in databases.items():
        if item.get("status") != "present":
            issues.append(f"{role}: {item.get('status')}")
    if not any(p["role"] == "site_api_process" for p in processes):
        issues.append("no running server.py process is visible from this runtime")
    if not any(p["role"] == "site_refresh_worker" for p in processes):
        issues.append("no running site_api.refresh_worker process is visible from this runtime")
    if not any(p["role"] == "possible_sector_index_worker" for p in processes):
        issues.append("no separate sector-index writer process is visible from this runtime")
    report = {
        "report_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "hostname": os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", ""),
        "runtime_context": args.runtime_context,
        "read_only": True,
        "status": "blocked" if issues else "inspected",
        "issues": issues,
        "environment_path_values": _safe_environment(),
        "databases": databases,
        "identity_comparisons": comparisons,
        "processes": processes,
        "notes": [
            "Path, device, inode, size, timestamps and mount details describe this execution namespace only.",
            "No path is inferred from a filename or from a historical report.",
            "The running index writer must be identified explicitly before deployment safety can be accepted.",
        ],
    }
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    markdown = _render_markdown(report)
    # Exclusive create protects against replacing a report created after preflight.
    created = []
    try:
        for target, data in ((json_path, payload), (md_path, markdown)):
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created.append(target)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
    except BaseException:
        for target in created:
            try:
                target.unlink()
            except OSError:
                pass
        raise
    print(json.dumps({
        "status": report["status"], "issues": issues,
        "output_json": str(json_path), "output_md": str(md_path),
    }, ensure_ascii=False))
    return 0 if not issues else 2


if __name__ == "__main__":
    raise SystemExit(main())
