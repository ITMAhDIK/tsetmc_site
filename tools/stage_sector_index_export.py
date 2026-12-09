#!/usr/bin/env python3
"""Validate and import a full Sector Index Export bundle into a new isolated SQLite DB.

The protected operational Sidecar must be supplied explicitly. Its file identity
is checked before and after staging. The target must not exist.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from sector_index_service.adapters.export_contract_adapter import stage_export_bundle


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return int(stat.st_dev), int(stat.st_ino)


def _write_exclusive(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-dir", required=True, help="verified full export bundle directory")
    parser.add_argument("--staging-db", required=True, help="new isolated staging SQLite path; must not exist")
    parser.add_argument("--protected-sidecar", required=True,
                        help="explicit active Site Sidecar path to protect; must already exist")
    parser.add_argument("--output-json", required=True, help="new import report JSON path")
    parser.add_argument("--output-md", required=True, help="new import report Markdown path")
    args = parser.parse_args(argv)

    protected = Path(args.protected_sidecar).expanduser().resolve(strict=True)
    if not protected.is_file():
        parser.error("--protected-sidecar must resolve to an existing regular file")
    protected_identity = _identity(protected)
    target = Path(args.staging_db).expanduser().absolute()
    if target.exists():
        parser.error(f"refusing to overwrite existing staging target: {target}")
    if target.resolve(strict=False) == protected:
        parser.error("staging-db path resolves to the protected operational Sidecar")
    outputs = [
        Path(args.output_json).expanduser().absolute(),
        Path(args.output_md).expanduser().absolute(),
    ]
    if outputs[0] == outputs[1] or target in outputs:
        parser.error("staging DB and report output paths must be distinct")
    for path in outputs:
        if path.exists():
            parser.error(f"refusing to overwrite existing report: {path}")
        if not path.parent.is_dir():
            parser.error(f"output directory does not exist: {path.parent}")

    try:
        result = stage_export_bundle(args.bundle_dir, target)
        stage_identity = _identity(target)
        if stage_identity == protected_identity:
            raise RuntimeError("staging database resolves to the protected Sidecar physical identity")
        conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=10.0)
        try:
            conn.execute("PRAGMA query_only=ON")
            integrity = [str(row[0]) for row in conn.execute("PRAGMA integrity_check")]
            if integrity != ["ok"]:
                raise RuntimeError(f"post-stage read-only integrity check failed: {integrity}")
            tables = sorted(str(row[0]) for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ))
            readonly = int(conn.execute("PRAGMA query_only").fetchone()[0])
        finally:
            conn.close()
        protected_after = _identity(protected)
        if protected_after != protected_identity:
            raise RuntimeError("protected Sidecar physical identity changed during staging")
        report = {
            "report_version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "staged",
            "read_only_validation": True,
            "protected_sidecar": {
                "resolved_path": str(protected),
                "device": protected_identity[0], "inode": protected_identity[1],
            },
            "staging_database": {
                "resolved_path": str(target.resolve()),
                "device": stage_identity[0], "inode": stage_identity[1],
                "physical_identity": f"{stage_identity[0]}:{stage_identity[1]}",
                "query_only_validation": readonly,
                "integrity_check": integrity,
                "tables": tables,
            },
            "import_result": result,
            "protected_sidecar_identity_unchanged": True,
            "production_database_modified_by_staging_cli": False,
        }
    except Exception as exc:
        print(f"sector-index staging failed: {exc}", file=sys.stderr)
        return 1

    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    markdown = "\n".join([
        "# Sector Index Staging Import",
        "",
        f"- Generated: {report['generated_at']}",
        "- Status: **staged**",
        f"- Staging DB: {target.resolve()}",
        f"- Protected Sidecar identity unchanged: **{report['protected_sidecar_identity_unchanged']}**",
        f"- Integrity check: {', '.join(integrity)}",
        f"- Imported row counts: {json.dumps(result.get('row_counts', {}), sort_keys=True)}",
        "",
        "This result proves staging bundle validation only. It does not prove production database readiness or authorize publication.",
        "",
    ])
    created: list[Path] = []
    try:
        for path, data in zip(outputs, (payload, markdown)):
            _write_exclusive(path, data)
            created.append(path)
    except BaseException:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise
    print(json.dumps({
        "status": "staged", "staging_db": str(target.resolve()),
        "output_json": str(outputs[0]), "output_md": str(outputs[1]),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
