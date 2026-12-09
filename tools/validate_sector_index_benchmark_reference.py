#!/usr/bin/env python3
"""Offline validation of an archived candidate TSETMC benchmark catalogue/history pair.

No network calls or paid API credits are used. A TSETMC source label in a
third-party catalogue is not treated as independent proof of official status.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from sector_index_service.validation.official_reference_loader import (
    load_tsetmc_sourced_fundai_reference,
)

REQUIRED_METHODOLOGY = (
    "index_type", "weighting", "return_method", "base_date", "base_value",
    "membership_basis", "shares_basis", "adjustment_method",
    "rebalance_frequency", "currency",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path_text: str) -> tuple[Path, Any]:
    path = Path(path_text).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"not a regular JSON file: {path}")
    return path, json.loads(path.read_text(encoding="utf-8"))


def _is_tsetmc_url(value: str) -> bool:
    parsed = urlparse(str(value or "").strip())
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (host == "tsetmc.com" or host.endswith(".tsetmc.com"))


def validate_candidate(
    catalogue: dict[str, Any],
    history: dict[str, Any],
    methodology: dict[str, Any],
    *,
    index_key: str,
    official_index_code: str,
    source_url: str,
    retrieved_at: str,
) -> dict[str, Any]:
    candidate = load_tsetmc_sourced_fundai_reference(catalogue, history, index_key)
    missing = [
        field for field in REQUIRED_METHODOLOGY
        if methodology.get(field) in (None, "")
    ]
    if methodology.get("base_value") not in (None, ""):
        try:
            if float(methodology["base_value"]) <= 0:
                missing.append("base_value_must_be_positive")
        except (TypeError, ValueError):
            missing.append("base_value_must_be_numeric")
    if methodology.get("base_date") not in (None, ""):
        try:
            from datetime import date
            date.fromisoformat(str(methodology["base_date"]))
        except ValueError:
            missing.append("base_date_must_be_iso_date")
    if not _is_tsetmc_url(source_url):
        raise ValueError("source URL must be an HTTPS TSETMC domain URL")
    if not str(official_index_code or "").strip():
        raise ValueError("an exact official index code must be supplied for review")
    try:
        datetime.fromisoformat(str(retrieved_at).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("retrieved_at must be an ISO-8601 timestamp") from exc
    return {
        "report_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "blocked" if missing else "pending_methodology_alignment",
        "candidate_source": {
            "catalogue_source_claim": candidate.source,
            "provider_market": candidate.market,
            "index_key": candidate.index_key,
            "catalogue_name": candidate.name,
            "operator_claimed_official_index_code": str(official_index_code).strip(),
            "operator_supplied_source_url": source_url,
            "retrieved_at": retrieved_at,
            "catalogue_payload_sha256_normalized": candidate.catalogue_payload_sha256,
            "history_payload_sha256_normalized": candidate.history_payload_sha256,
            "observation_count": len(candidate.observations),
            "first_observation_date": candidate.observations[0].date,
            "last_observation_date": candidate.observations[-1].date,
            "base_date_from_methodology": methodology.get("base_date"),
            "base_value_from_methodology": methodology.get("base_value"),
        },
        "methodology": methodology,
        "methodology_missing_fields": sorted(set(missing)),
        "official_status": "not_independently_verified_from_tsetmc_archive",
        "methodology_alignment_status": "pending",
        "publication_allowed": False,
        "paid_api_used": False,
        "notes": [
            "The catalogue's source=tsetmc label is a third-party provenance claim, not independent proof of official TSETMC publication.",
            "The exact official index code and source URL must be checked against an authoritative TSETMC archive by the owner.",
            "This command validates archived payload structure and methodology metadata only; it does not compare numerical values.",
            "Do not activate the benchmark or use it for Relative Strength/Sector Rotation until methodology alignment is independently approved.",
        ],
    }


def _render_markdown(report: dict[str, Any]) -> str:
    candidate = report["candidate_source"]
    lines = [
        "# Archived Sector Index Benchmark Candidate",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Validation status: **{report['status']}**",
        f"- Official status: **{report['official_status']}**",
        f"- Methodology alignment: **{report['methodology_alignment_status']}**",
        f"- Publication allowed: **{report['publication_allowed']}**",
        "",
        "## Source candidate",
        "",
        f"- Index key: {candidate['index_key']}",
        f"- Claimed official code: {candidate['operator_claimed_official_index_code']}",
        f"- Catalogue name: {candidate['catalogue_name']}",
        f"- Provider source claim: {candidate['catalogue_source_claim']}",
        f"- Source URL: {candidate['operator_supplied_source_url']}",
        f"- Observations: {candidate['observation_count']}",
        f"- Date range: {candidate['first_observation_date']} to {candidate['last_observation_date']}",
        f"- Normalized history SHA-256: {candidate['history_payload_sha256_normalized']}",
        "",
        "## Missing methodology fields",
        "",
    ]
    lines.extend([f"- {field}" for field in report["methodology_missing_fields"]] or ["- None"])
    lines.extend(["", "## Methodology metadata", ""])
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    for field in REQUIRED_METHODOLOGY:
        lines.append("| %s | %s |" % (field, report["methodology"].get(field, "MISSING")))
    lines.extend(["", "## Important limitations", ""])
    lines.extend(f"- {note}" for note in report["notes"])
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue-json", required=True)
    parser.add_argument("--history-json", required=True)
    parser.add_argument("--methodology-json", required=True,
                        help="owner-reviewed methodology metadata JSON object")
    parser.add_argument("--index-key", required=True)
    parser.add_argument("--official-index-code", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--retrieved-at", required=True, help="ISO-8601 archive retrieval timestamp")
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-md", required=True)
    args = parser.parse_args(argv)
    outputs = [
        Path(args.output_json).expanduser().absolute(),
        Path(args.output_md).expanduser().absolute(),
    ]
    if outputs[0] == outputs[1]:
        parser.error("output files must be different")
    for path in outputs:
        if path.exists():
            parser.error(f"refusing to overwrite existing file: {path}")
        if not path.parent.is_dir():
            parser.error(f"output directory does not exist: {path.parent}")
    try:
        catalogue_path, catalogue = _read_json(args.catalogue_json)
        history_path, history = _read_json(args.history_json)
        methodology_path, methodology = _read_json(args.methodology_json)
        if not isinstance(catalogue, dict) or not isinstance(history, dict) or not isinstance(methodology, dict):
            raise ValueError("catalogue, history and methodology JSON roots must be objects")
        report = validate_candidate(
            catalogue, history, methodology,
            index_key=args.index_key,
            official_index_code=args.official_index_code,
            source_url=args.source_url,
            retrieved_at=args.retrieved_at,
        )
        report["raw_files"] = {
            "catalogue": {"path": str(catalogue_path), "sha256": _sha256(catalogue_path)},
            "history": {"path": str(history_path), "sha256": _sha256(history_path)},
            "methodology": {"path": str(methodology_path), "sha256": _sha256(methodology_path)},
        }
    except Exception as exc:
        print(f"benchmark candidate validation failed: {exc}", file=sys.stderr)
        return 1
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    markdown = _render_markdown(report)
    created: list[Path] = []
    try:
        for path, value in zip(outputs, (payload, markdown)):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created.append(path)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(value)
    except BaseException:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise
    print(json.dumps({
        "status": report["status"],
        "official_status": report["official_status"],
        "publication_allowed": False,
        "output_json": str(outputs[0]),
        "output_md": str(outputs[1]),
    }, ensure_ascii=False))
    return 0 if report["status"] == "pending_methodology_alignment" else 2


if __name__ == "__main__":
    raise SystemExit(main())
