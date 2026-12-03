#!/usr/bin/env python3
"""Probe public TSETMC official index-history endpoints without using paid APIs.

This is a diagnostic collector only. It never substitutes provider-calculated
series for exchange-published references and never treats an empty response as
a valid benchmark.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

INDEX_IDS = {
    "tedpix_candidate_1": "32097828799138957",
    "tedpix_candidate_2": "32097828820363860",
    "equal_weight": "67130298613737946",
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Accept": "application/json,text/plain,text/csv,*/*",
    "Referer": "https://www.tsetmc.com/",
}


def probe(name: str, url: str) -> dict:
    item = {"name": name, "url": url, "http_status": None, "content_type": None,
            "bytes": 0, "row_count": 0, "json_keys": [], "sample": "", "records": [], "error": None}
    try:
        req = Request(url, headers=HEADERS)
        with urlopen(req, timeout=5) as response:
            raw = response.read(8 * 1024 * 1024)
            item["http_status"] = response.status
            item["content_type"] = response.headers.get("Content-Type")
            item["bytes"] = len(raw)
        decoded = raw.decode("utf-8-sig", errors="replace").strip()
        item["sample"] = decoded[:500]
        if decoded:
            try:
                payload = json.loads(decoded)
                item["json_keys"] = list(payload) if isinstance(payload, dict) else []
                for key in ("indexB2", "indexB1", "instrumentIdentity", "instrumentInfo", "data", "result"):
                    value = payload.get(key) if isinstance(payload, dict) else None
                    if isinstance(value, list):
                        item["row_count"] = len(value)
                        item["records"] = value[:500] if name == "cdn_all_index_catalogue" else value[:2]
                        item["sample"] = json.dumps(value[:2], ensure_ascii=False)[:1200]
                        break
                    if isinstance(value, dict):
                        item["row_count"] = 1
                        item["records"] = [value]
                        item["sample"] = json.dumps(value, ensure_ascii=False)[:1600]
                        break
                else:
                    if isinstance(payload, list):
                        item["row_count"] = len(payload)
            except json.JSONDecodeError:
                item["row_count"] = sum(1 for line in decoded.replace("\\r", "").split(";") if line.strip())
        item["has_observations"] = item["row_count"] >= 2
    except HTTPError as exc:
        item["http_status"] = exc.code
        item["error"] = f"HTTPError: {exc.reason}"
        try:
            item["sample"] = exc.read(500).decode("utf-8", errors="replace")
        except Exception:
            pass
    except (URLError, TimeoutError, OSError) as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"
    return item


def main() -> int:
    results = []
    catalogue = probe(
        "cdn_all_index_catalogue",
        "https://cdn.tsetmc.com/api/Index/GetIndexB1LastAll/All/1",
    )
    results.append(catalogue)
    for label, code in INDEX_IDS.items():
        results.append(probe(
            f"cdn_index_history_{label}",
            f"https://cdn.tsetmc.com/api/Index/GetIndexB2History/{code}",
        ))

    identity_codes = {
        "abadana_sample": "47865386295478927",
        "foolad_melli_sample": "35425587644337450",
        "bank_dey_sample": "44818950263583523",
    }
    for label, code in identity_codes.items():
        results.append(probe(
            f"cdn_instrument_identity_{label}",
            f"https://cdn.tsetmc.com/api/Instrument/GetInstrumentIdentity/{code}",
        ))

    catalogue_records = catalogue.get("records", [])
    catalogue_index_summary = [
        {
            "insCode": row.get("insCode"),
            "lVal30": row.get("lVal30"),
            "lVal18": row.get("lVal18"),
            "lVal18AFC": row.get("lVal18AFC"),
            "keys": sorted(row.keys()),
        }
        for row in catalogue_records
        if isinstance(row, dict)
    ]
    report = {
        "probe_version": 2,
        "source_policy": "TSETMC exchange-published endpoints only; no Fundai API or paid key",
        "index_id_candidates": INDEX_IDS,
        "results": results,
        "official_reference_route_available": any(
            row.get("has_observations") for row in results
            if row["name"].startswith(("cdn_index_history_", "members_chart_history_", "old_chart_history_"))
        ),
        "catalogue_available": bool(catalogue.get("has_observations")),
        "catalogue_index_summary": catalogue_index_summary,
        "official_history_samples": [
            {"name": row["name"], "row_count": row["row_count"], "sample": row["sample"]}
            for row in results
            if row.get("has_observations") and row["name"].startswith("cdn_index_history_")
        ],
        "instrument_identity_samples": [
            {"name": row["name"], "http_status": row["http_status"], "row_count": row["row_count"], "sample": row["sample"]}
            for row in results
            if row["name"].startswith("cdn_instrument_identity_")
        ],
    }
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "output/tsetmc_official_index_probe.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "catalogue_available": report["catalogue_available"],
        "official_reference_route_available": report["official_reference_route_available"],
        "successful_routes": [x["name"] for x in results if x.get("has_observations")],
        "catalogue_count": len(catalogue_index_summary),
        "catalogue_index_summary": catalogue_index_summary,
        "official_history_samples": report["official_history_samples"],
        "instrument_identity_samples": report["instrument_identity_samples"],
        "failed_routes": [{"name": x["name"], "status": x["http_status"], "error": x["error"]}
                          for x in results if not x.get("has_observations")],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
