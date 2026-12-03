#!/usr/bin/env python3
"""Fetch current TSETMC industry identities and official industry-index histories.

cgrValCot is a trading-market group. Industry classification is cSecVal/lSecVal
from Instrument/GetInstrumentIdentity and must never be inferred from cgrValCot.
All source observations and unresolved rows are retained in the output report.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from openpyxl import load_workbook

BASE = "https://cdn.tsetmc.com/api"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.tsetmc.com/",
}
MAIN_INDEX_CODE = "32097828799138957"
EQUAL_WEIGHT_INDEX_CODE = "67130298613737946"


def text_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize_sector_code(value) -> str:
    if value is None:
        return ""
    code = text_value(value)
    if not code:
        return ""
    if code.isdigit() and len(code) == 1:
        return code.zfill(2)
    return code


def fetch_json(url: str, timeout: float = 8.0, retries: int = 1):
    last_error = None
    for attempt in range(retries + 1):
        try:
            request = Request(url, headers=HEADERS)
            with urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                return json.loads(response.read().decode("utf-8-sig"))
        except HTTPError as exc:
            last_error = f"HTTP {exc.code}: {exc.reason}"
            if exc.code not in (408, 425, 429, 500, 502, 503, 504) or attempt >= retries:
                break
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt >= retries:
                break
        time.sleep(0.25 * (attempt + 1))
    raise RuntimeError(last_error or "unknown fetch error")


def read_classification(path: Path):
    wb = load_workbook(path, read_only=True, data_only=True)
    records = {}
    try:
        for sheet_name in ("Eligible_TSE", "Eligible_IFB"):
            if sheet_name not in wb.sheetnames:
                continue
            ws = wb[sheet_name]
            rows = ws.iter_rows(values_only=True)
            try:
                headers = [str(x).strip() if x is not None else "" for x in next(rows)]
            except StopIteration:
                continue
            positions = {name: i for i, name in enumerate(headers)}
            for row in rows:
                code_index = positions.get("ins_code")
                if code_index is None or code_index >= len(row) or row[code_index] in (None, ""):
                    continue
                code = text_value(row[code_index])
                if not code:
                    continue

                def cell(name):
                    i = positions.get(name)
                    return row[i] if i is not None and i < len(row) else None

                records[code] = {
                    "ins_code": code,
                    "symbol": text_value(cell("Symbol")),
                    "market": text_value(cell("Market")),
                    "market_group_code": text_value(cell("cgrValCot")),
                    "market_group_name": text_value(cell("cgrValCotTitle")),
                    "sheet": sheet_name,
                    "eligibility_decision": str(cell("Eligibility decision") or "").strip(),
                }
    finally:
        wb.close()
    return records


def selected_workbook_codes(root: Path) -> set[str]:
    codes = set()
    for path in root.glob("*.xlsx"):
        if path.name == "instrument_classification.xlsx" or path.name.startswith("~$"):
            continue
        match = re.search(r"_([0-9]{10,})\.xlsx$", path.name)
        if match:
            codes.add(match.group(1))
    return codes


def fetch_industrial_groups():
    payload = fetch_json(f"{BASE}/StaticData/GetStaticData")
    rows = payload.get("staticData", []) if isinstance(payload, dict) else []
    groups = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("type") != "IndustrialGroup":
            continue
        code = normalize_sector_code(row.get("code"))
        if not code:
            continue
        groups.append({
            "sector_code": code,
            "sector_name": text_value(
                row.get("name") or row.get("title") or row.get("lVal30") or row.get("value")
            ),
            "static_data_record": row,
        })
    return sorted(groups, key=lambda x: x["sector_code"])


def fetch_related_company_members(group: dict, records: dict, timeout: float):
    url = f"{BASE}/ClosingPrice/GetRelatedCompany/{group['sector_code']}"
    payload = fetch_json(url, timeout=timeout)
    rows = payload.get("relatedCompany", []) if isinstance(payload, dict) else []
    mapped = []
    raw_members = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        instrument = row.get("instrument") if isinstance(row.get("instrument"), dict) else row
        raw_members.append(instrument)
        code = text_value(instrument.get("insCode") or row.get("insCode"))
        if code not in records:
            continue
        sector = instrument.get("sector") or {}
        sub_sector = instrument.get("subSector") or {}
        mapped_record = dict(records[code])
        mapped_record.update({
            "sector_code": normalize_sector_code(sector.get("cSecVal")) or group["sector_code"],
            "sector_name": text_value(sector.get("lSecVal")) or group.get("sector_name", ""),
            "sector_source_date": sector.get("dEven"),
            "subsector_code": text_value(sub_sector.get("cSoSecVal")),
            "subsector_name": text_value(sub_sector.get("lSoSecVal")),
            "identity_source": url,
            "identity_status": "ok_related_company",
            "mapping_source": "GetRelatedCompany",
        })
        mapped.append((code, mapped_record))
    history = payload.get("relatedCompanyThirtyDayHistory", []) if isinstance(payload, dict) else []
    return group["sector_code"], mapped, raw_members, history


def fetch_identity(code: str, record: dict, timeout: float):
    url = f"{BASE}/Instrument/GetInstrumentIdentity/{code}"
    try:
        payload = fetch_json(url, timeout=timeout)
        identity = payload.get("instrumentIdentity") or payload.get("instrumentInfo") or payload
        if not isinstance(identity, dict):
            raise RuntimeError("instrument identity payload is not an object")
        sector = identity.get("sector") or {}
        sub_sector = identity.get("subSector") or {}
        sector_code = normalize_sector_code(sector.get("cSecVal"))
        result = dict(record)
        result.update({
            "sector_code": sector_code,
            "sector_name": str(sector.get("lSecVal") or "").strip(),
            "sector_source_date": sector.get("dEven"),
            "subsector_code": str(sub_sector.get("cSoSecVal") or "").strip(),
            "subsector_name": str(sub_sector.get("lSoSecVal") or "").strip(),
            "identity_source": url,
            "identity_status": "ok" if sector_code else "missing_sector_code",
        })
        return code, result
    except Exception as exc:
        result = dict(record)
        result.update({
            "sector_code": "",
            "sector_name": "",
            "subsector_code": "",
            "subsector_name": "",
            "identity_source": url,
            "identity_status": "fetch_error",
            "error": f"{type(exc).__name__}: {exc}",
        })
        return code, result


def fetch_index_catalogue():
    payload = fetch_json(f"{BASE}/Index/GetIndexB1LastAll/All/1")
    rows = payload.get("indexB1", []) if isinstance(payload, dict) else []
    catalogue = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("lVal30") or "").strip()
        match = re.match(r"^\s*(\d{1,2})\s*[-–]?\s*", name)
        if not match:
            match = re.search(r"(\d{1,2})\s*$", name)
        sector_code = normalize_sector_code(match.group(1)) if match else ""
        if sector_code:
            catalogue.append({
                "sector_code": sector_code,
                "sector_name_official": name,
                "index_code": str(row.get("insCode") or "").strip(),
                "last_value": row.get("xDrNivJIdx004"),
                "last_date": row.get("dEven"),
            })
    return catalogue


def fetch_index_history(item: dict, timeout: float):
    code = item["index_code"]
    url = f"{BASE}/Index/GetIndexB2History/{code}"
    try:
        payload = fetch_json(url, timeout=timeout)
        rows = payload.get("indexB2", []) if isinstance(payload, dict) else []
        series = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            day = str(row.get("dEven") or "")
            value = row.get("xNivInuClMresIbs")
            if len(day) != 8 or not day.isdigit() or value is None:
                continue
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if numeric > 0:
                series.append({"date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "close": numeric})
        series.sort(key=lambda x: x["date"])
        return item["sector_code"], {
            **item,
            "history_status": "ok" if len(series) >= 2 else "insufficient_history",
            "observation_count": len(series),
            "first_date": series[0]["date"] if series else None,
            "last_date": series[-1]["date"] if series else None,
            "series": series,
            "history_source": url,
        }
    except Exception as exc:
        return item["sector_code"], {
            **item,
            "history_status": "fetch_error",
            "observation_count": 0,
            "series": [],
            "history_source": url,
            "error": f"{type(exc).__name__}: {exc}",
        }


def fetch_market_index_history(key: str, code: str, timeout: float):
    url = f"{BASE}/Index/GetIndexB2History/{code}"
    payload = fetch_json(url, timeout=timeout)
    rows = payload.get("indexB2", []) if isinstance(payload, dict) else []
    series = []
    for row in rows if isinstance(rows, list) else []:
        day = str(row.get("dEven") or "")
        value = row.get("xNivInuClMresIbs")
        if len(day) == 8 and day.isdigit() and value is not None:
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if numeric > 0:
                series.append({"date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "close": numeric})
    series.sort(key=lambda x: x["date"])
    return {
        "index_key": key,
        "index_code": code,
        "history_status": "ok" if len(series) >= 2 else "insufficient_history",
        "observation_count": len(series),
        "first_date": series[0]["date"] if series else None,
        "last_date": series[-1]["date"] if series else None,
        "series": series,
        "source": url,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_dir")
    parser.add_argument("--output", default="output/tsetmc_industry_classification.json")
    parser.add_argument("--dataset-revision", default="")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--selected-only", action="store_true")
    parser.add_argument("--classification-only", action="store_true")
    args = parser.parse_args()

    root = Path(args.dataset_dir)
    classification_path = root / "instrument_classification.xlsx"
    if not classification_path.is_file():
        raise SystemExit(f"missing classification workbook: {classification_path}")
    all_records = read_classification(classification_path)
    if not all_records:
        raise SystemExit("no eligible instruments found in classification workbook")

    all_selected_workbook_codes = selected_workbook_codes(root)
    selected_codes = all_selected_workbook_codes & set(all_records)
    records = (
        {code: all_records[code] for code in sorted(selected_codes)}
        if args.selected_only else all_records
    )
    if not records:
        raise SystemExit("no instruments selected for industry identity fetch")
    fetched = {}
    ambiguous_codes = set()
    group_fetch_errors = []
    official_sector_members = {}
    related_history_by_group = {}
    static_groups = fetch_industrial_groups()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(fetch_related_company_members, group, records, args.timeout): group
            for group in static_groups
        }
        for index, future in enumerate(as_completed(futures), start=1):
            group = futures[future]
            try:
                group_code, members, raw_members, history_rows = future.result()
                official_sector_members[group_code] = raw_members
                related_history_by_group[group_code] = history_rows
            except Exception as exc:
                group_fetch_errors.append({
                    "sector_code": group["sector_code"],
                    "error": f"{type(exc).__name__}: {exc}",
                })
                members = []
            for code, item in members:
                previous = fetched.get(code)
                if previous and previous.get("sector_code") != item.get("sector_code"):
                    ambiguous_codes.add(code)
                    fetched.pop(code, None)
                elif code not in ambiguous_codes:
                    fetched[code] = item
            if index % 10 == 0 or index == len(futures):
                print(f"official related-company groups progress: {index}/{len(futures)}")

    fallback_codes = sorted((set(records) - set(fetched)) | ambiguous_codes)
    if fallback_codes:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = {
                executor.submit(fetch_identity, code, records[code], args.timeout): code
                for code in fallback_codes
            }
            for index, future in enumerate(as_completed(futures), start=1):
                code, item = future.result()
                item["mapping_source"] = "GetInstrumentIdentity fallback"
                if item.get("sector_code"):
                    fetched[code] = item
                else:
                    fetched[code] = item
                if index % 100 == 0 or index == len(futures):
                    print(f"identity fallback progress: {index}/{len(futures)}")

    sector_counts = {}
    for item in fetched.values():
        code = item.get("sector_code")
        if code:
            sector_counts[code] = sector_counts.get(code, 0) + 1

    selected_missing = sorted(
        code for code in selected_codes
        if code not in fetched or not fetched[code].get("sector_code")
    )
    mapped_count = sum(bool(x.get("sector_code")) for x in fetched.values())
    overall_coverage = mapped_count / len(records)
    catalogue = []
    relevant_catalogue = []
    histories = {}
    market_histories = {}
    if not args.classification_only:
        catalogue = fetch_index_catalogue()
        catalogue_by_sector = {x["sector_code"]: x for x in catalogue}
        relevant_catalogue = [catalogue_by_sector[x] for x in sorted(sector_counts) if x in catalogue_by_sector]

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = [executor.submit(fetch_index_history, item, args.timeout) for item in relevant_catalogue]
            for index, future in enumerate(as_completed(futures), start=1):
                sector_code, item = future.result()
                histories[sector_code] = item
                if index % 10 == 0 or index == len(futures):
                    print(f"official industry index history progress: {index}/{len(futures)}")

        for key, code in (("tedpix", MAIN_INDEX_CODE), ("equal_weight", EQUAL_WEIGHT_INDEX_CODE)):
            try:
                market_histories[key] = fetch_market_index_history(key, code, args.timeout)
            except Exception as exc:
                market_histories[key] = {
                    "index_key": key, "index_code": code, "history_status": "fetch_error",
                    "observation_count": 0, "series": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }

    selected_coverage = (
        1.0 - len(selected_missing) / len(selected_codes)
        if selected_codes else 0.0
    )
    successful_history_count = sum(x.get("history_status") == "ok" for x in histories.values())
    selected_sector_codes = {
        fetched[code]["sector_code"] for code in selected_codes
        if code in fetched and fetched[code].get("sector_code")
    }
    selected_groups_missing_official_index = []
    market_history_ok = True
    if not args.classification_only:
        selected_groups_missing_official_index = sorted(
            code for code in selected_sector_codes
            if code not in catalogue_by_sector or histories.get(code, {}).get("history_status") != "ok"
        )
        market_history_ok = bool(market_histories) and all(
            item.get("history_status") == "ok" for item in market_histories.values()
        )
    status = (
        "pass"
        if selected_coverage == 1.0
        and overall_coverage >= 0.95
        and (args.classification_only or (
            not selected_groups_missing_official_index and market_history_ok
        ))
        else "blocked"
    )
    report = {
        "schema_version": 1,
        "source": "TSETMC official CDN API",
        "dataset_revision": args.dataset_revision,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "counts": {
            "eligible_instruments": len(records),
            "instruments_with_sector_code": mapped_count,
            "overall_sector_coverage_pct": round(overall_coverage * 100, 4),
            "selected_workbooks": len(selected_codes),
            "selected_workbooks_outside_eligible_classification": len(all_selected_workbook_codes - set(all_records)),
            "selected_workbooks_with_sector_code": len(selected_codes) - len(selected_missing),
            "selected_workbook_sector_coverage_pct": round(selected_coverage * 100, 4),
            "industry_group_count": len(sector_counts),
            "official_industry_index_count": len(relevant_catalogue),
            "official_industry_histories_successful": successful_history_count,
            "official_industry_histories_total": len(histories),
            "selected_groups_missing_official_index": selected_groups_missing_official_index,
            "market_index_histories_ok": market_history_ok,
        },
        "classification_semantics": {
            "primary_mapping_source": "ClosingPrice/GetRelatedCompany/{cSecVal}",
            "fallback_mapping_source": "Instrument/GetInstrumentIdentity/{insCode}",
            "static_industrial_group_count": len(static_groups),
            "identity_fallback_count": len(fallback_codes),
            "ambiguous_mapping_count": len(ambiguous_codes),
            "related_company_group_fetch_error_count": len(group_fetch_errors),
            "sector_code_field": "cSecVal",
            "sector_name_field": "lSecVal",
            "market_group_field": "cgrValCot",
            "note": "cgrValCot is a market/trading group code and is not an industry code.",
        },
        "sector_member_counts": dict(sorted(sector_counts.items())),
        "selected_workbook_missing_sector_codes": selected_missing,
        "related_company_group_fetch_errors": group_fetch_errors,
        "instruments": fetched,
        "official_index_catalogue": catalogue,
        "official_industry_index_histories": histories,
        "official_sector_members": official_sector_members,
        "related_company_thirty_day_history": related_history_by_group,
        "related_company_history_samples": {
            code: {
                "row_count": len(rows),
                "first_row_keys": sorted(rows[0].keys()) if rows and isinstance(rows[0], dict) else [],
                "first_rows": rows[:2],
            }
            for code, rows in related_history_by_group.items()
        },
        "official_market_index_histories": market_histories,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "status": status,
        "counts": report["counts"],
        "selected_workbook_missing_sector_codes": len(selected_missing),
        "official_industry_history_failures": [
            code for code, row in histories.items() if row.get("history_status") != "ok"
        ],
    }, ensure_ascii=False, indent=2))
    if status != "pass":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
