#!/usr/bin/env python3
"""Collect authoritative TSETMC industry classification and official index references.

Industry classification is sector.cSecVal/lSecVal. cgrValCot is a market/trading
group code and must not be used as an industry code. Official index membership,
member 30-day history and published index history are collected from the
TSETMC GetIndexCompany endpoint.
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
MAIN_INDEX_CODE = "32097828799138957"  # TEDPIX: price + cash-return index
EQUAL_WEIGHT_INDEX_CODE = "67130298613737946"  # Equal-weight total-return index
PRICE_WEIGHTED_INDEX_CODE = "5798407779416661"  # Price-only market-cap index
PRICE_EQUAL_WEIGHT_INDEX_CODE = "8384385859414435"  # Price-only equal-weight index


def text_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize_sector_code(value) -> str:
    code = text_value(value)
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


def records_from(payload, key):
    value = payload.get(key, []) if isinstance(payload, dict) else []
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        return [value]
    return []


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
                headers = [text_value(x) for x in next(rows)]
            except StopIteration:
                continue
            positions = {name: i for i, name in enumerate(headers)}
            for row in rows:
                code_index = positions.get("ins_code")
                if code_index is None or code_index >= len(row):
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
                    "eligibility_decision": text_value(cell("Eligibility decision")),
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


def payload_number(value):
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if numeric > 0 else None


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
        shares_value = payload_number(identity.get("zTitad"))
        result.update({
            "sector_code": sector_code,
            "sector_name": text_value(sector.get("lSecVal")),
            "sector_source_date": sector.get("dEven"),
            "subsector_code": text_value(sub_sector.get("cSoSecVal")),
            "subsector_name": text_value(sub_sector.get("lSoSecVal")),
            "shares_outstanding": shares_value,
            "base_volume": payload_number(identity.get("baseVol")),
            "identity_source": url,
            "identity_status": "ok" if sector_code else "missing_sector_code",
            "mapping_source": "Instrument/GetInstrumentIdentity",
        })
        info_url = f"{BASE}/Instrument/GetInstrumentInfo/{code}"
        try:
            info_payload = fetch_json(info_url, timeout=timeout)
            info = info_payload.get("instrumentInfo") or info_payload
            if not isinstance(info, dict):
                raise RuntimeError("instrument info payload is not an object")
            result.update({
                "instrument_info_status": "ok",
                "instrument_info_source": info_url,
                "free_float_pct": payload_number(info.get("kAjCapValCpsIdx")),
                "shares_outstanding": (
                    shares_value or payload_number(info.get("zTitad"))
                ),
            })
        except Exception as info_exc:
            result.update({
                "instrument_info_status": "fetch_error",
                "instrument_info_source": info_url,
                "instrument_info_error": f"{type(info_exc).__name__}: {info_exc}",
                "free_float_pct": None,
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
            "mapping_source": "Instrument/GetInstrumentIdentity",
            "error": f"{type(exc).__name__}: {exc}",
        })
        return code, result


def fetch_share_changes(code: str, timeout: float):
    url = f"{BASE}/Instrument/GetInstrumentShareChange/{code}"
    try:
        payload = fetch_json(url, timeout=timeout)
        rows = records_from(payload, "instrumentShareChange")
        unique = {}
        for row in rows:
            day = text_value(row.get("dEven"))
            old_shares = payload_number(row.get("numberOfShareOld"))
            new_shares = payload_number(row.get("numberOfShareNew"))
            if len(day) != 8 or not day.isdigit() or old_shares is None or new_shares is None:
                continue
            key = (day, old_shares, new_shares)
            unique[key] = {
                "insCode": code,
                "dEven": int(day),
                "numberOfShareOld": old_shares,
                "numberOfShareNew": new_shares,
            }
        return code, {
            "status": "ok",
            "source": url,
            "event_count": len(unique),
            "events": [unique[key] for key in sorted(unique)],
        }
    except Exception as exc:
        return code, {
            "status": "fetch_error",
            "source": url,
            "event_count": 0,
            "events": [],
            "error": f"{type(exc).__name__}: {exc}",
        }


def fetch_index_catalogue(timeout: float):
    payload = fetch_json(f"{BASE}/Index/GetIndexB1LastAll/All/1", timeout=timeout)
    rows = records_from(payload, "indexB1")
    catalogue = []
    for row in rows:
        name = text_value(row.get("lVal30"))
        match = re.match(r"^\s*(\d{1,2})\s*[-–]?\s*", name)
        if not match:
            match = re.search(r"(\d{1,2})\s*$", name)
        sector_code = normalize_sector_code(match.group(1)) if match else ""
        if not sector_code:
            continue
        catalogue.append({
            "sector_code": sector_code,
            "sector_name_official": name,
            "index_code": text_value(row.get("insCode")),
            "last_value": row.get("xDrNivJIdx004"),
            "last_date": row.get("dEven"),
        })
    # The catalogue occasionally contains duplicate snapshots for one sector.
    unique = {}
    for item in catalogue:
        unique[item["sector_code"]] = item
    return sorted(unique.values(), key=lambda x: x["sector_code"])


def parse_index_series(rows):
    series = []
    for row in rows:
        day = text_value(row.get("dEven") or row.get("date"))
        value = row.get("xNivInuClMresIbs")
        if value is None:
            value = row.get("xNivInuPbMresIbs")
        if len(day) != 8 or not day.isdigit() or value is None:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if numeric > 0:
            series.append({"date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "close": numeric})
    by_date = {row["date"]: row for row in series}
    return [by_date[key] for key in sorted(by_date)]


def fetch_index_b2_history(index_code: str, timeout: float):
    url = f"{BASE}/Index/GetIndexB2History/{index_code}"
    payload = fetch_json(url, timeout=timeout)
    return parse_index_series(records_from(payload, "indexB2")), url


def fetch_index_company_payload(item: dict, timeout: float):
    url = f"{BASE}/ClosingPrice/GetIndexCompany/{item['index_code']}"
    payload = fetch_json(url, timeout=timeout)
    members = records_from(payload, "indexCompany")
    member_history = records_from(payload, "relatedCompanyThirtyDayHistory")
    index_history = parse_index_series(records_from(payload, "indexHistory"))
    history_source = url
    if len(index_history) < 2:
        index_history, history_source = fetch_index_b2_history(item["index_code"], timeout)
    return item["sector_code"], {
        **item,
        "members": members,
        "member_count": len(members),
        "member_history": member_history,
        "member_history_count": len(member_history),
        "index_history": index_history,
        "index_history_count": len(index_history),
        "index_history_source": history_source,
        "payload_source": url,
        "payload_top_level_keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
        "member_first_row_keys": sorted(members[0].keys()) if members else [],
        "member_history_first_row_keys": sorted(member_history[0].keys()) if member_history else [],
        "index_history_first_row_keys": sorted(records_from(payload, "indexHistory")[0].keys())
        if records_from(payload, "indexHistory") else [],
        "member_history_sample": member_history[:2],
        "index_history_sample": index_history[:2],
    }



def fetch_market_index_memberships(timeout: float):
    """Fetch current official membership and 30-day member observations for market benchmarks.

    This is deliberately separate from industry classification: market indices do
    not have a cSecVal sector code, but the same official GetIndexCompany feed
    exposes their member snapshot and short-window member observations when available.
    """
    results = {}
    specs = (
        ("tedpix", MAIN_INDEX_CODE, "شاخص کل (قیمت و بازده نقدی)"),
        ("equal_weight", EQUAL_WEIGHT_INDEX_CODE, "شاخص کل هم وزن (بازده کل)"),
        ("price_weighted", PRICE_WEIGHTED_INDEX_CODE, "شاخص قیمت (وزنی-ارزشی)"),
        ("price_equal_weight", PRICE_EQUAL_WEIGHT_INDEX_CODE, "شاخص قیمت (هم وزن)"),
    )
    for key, index_code, name in specs:
        item = {
            "sector_code": key,
            "sector_name_official": name,
            "index_code": index_code,
        }
        try:
            results[key] = {
                "membership_status": "ok",
                **fetch_index_company_payload(item, timeout),
            }
        except Exception as exc:
            results[key] = {
                **item,
                "membership_status": "fetch_error",
                "members": [],
                "member_count": 0,
                "member_history": [],
                "member_history_count": 0,
                "index_history": [],
                "index_history_count": 0,
                "error": f"{type(exc).__name__}: {exc}",
            }
    return results

def fetch_market_index_history(key: str, code: str, timeout: float):
    series, url = fetch_index_b2_history(code, timeout)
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


def classification_fetch_status(
    selected_coverage: float,
    membership_mismatches: list[str],
    groups_with_history_failure: list[str],
    market_history_ok: bool,
    *,
    classification_only: bool = False,
) -> str:
    """An absent published industry index is reportable, not a failed API fetch."""
    if selected_coverage != 1.0 or membership_mismatches:
        return "blocked"
    if not classification_only and (groups_with_history_failure or not market_history_ok):
        return "blocked"
    return "pass"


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

    all_selected_codes = selected_workbook_codes(root)
    selected_codes = all_selected_codes & set(all_records)
    records = (
        {code: all_records[code] for code in sorted(selected_codes)}
        if args.selected_only else all_records
    )
    if not records:
        raise SystemExit("no instruments selected for industry identity fetch")

    fetched = {
        code: {
            **record,
            "sector_code": "",
            "sector_name": "",
            "official_index_sector_code": "",
            "official_index_member": False,
            "identity_status": "not_requested",
            "mapping_source": "",
        }
        for code, record in records.items()
    }

    catalogue = []
    official_sector_members = {}
    member_history_by_group = {}
    histories = {}
    membership_to_group = {}
    membership_ambiguous_codes = set()
    if not args.classification_only:
        catalogue = fetch_index_catalogue(args.timeout)
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = {
                executor.submit(fetch_index_company_payload, item, args.timeout): item
                for item in catalogue
            }
            for index, future in enumerate(as_completed(futures), start=1):
                item = futures[future]
                sector_code = item["sector_code"]
                try:
                    code, payload = future.result()
                except Exception as exc:
                    histories[sector_code] = {
                        **item,
                        "history_status": "fetch_error",
                        "member_count": 0,
                        "member_history_count": 0,
                        "index_history_count": 0,
                        "index_history": [],
                        "members": [],
                        "member_history": [],
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                    continue
                official_sector_members[code] = payload["members"]
                member_history_by_group[code] = payload["member_history"]
                histories[code] = {
                    **payload,
                    "history_status": "ok" if len(payload["index_history"]) >= 2 else "insufficient_history",
                    "observation_count": payload["index_history_count"],
                    "first_date": payload["index_history"][0]["date"] if payload["index_history"] else None,
                    "last_date": payload["index_history"][-1]["date"] if payload["index_history"] else None,
                    "series": payload["index_history"],
                }
                for member in payload["members"]:
                    instrument = member.get("instrument") if isinstance(member.get("instrument"), dict) else member
                    code_value = text_value(instrument.get("insCode") or member.get("insCode"))
                    if not code_value:
                        continue
                    previous = membership_to_group.get(code_value)
                    if previous and previous != code:
                        membership_ambiguous_codes.add(code_value)
                        membership_to_group.pop(code_value, None)
                    elif code_value not in membership_ambiguous_codes:
                        membership_to_group[code_value] = code
                if index % 10 == 0 or index == len(futures):
                    print(f"official index membership progress: {index}/{len(futures)}")

    market_index_payloads = (
        fetch_market_index_memberships(args.timeout)
        if not args.classification_only else {}
    )
    market_index_members = {
        key: payload.get("members", [])
        for key, payload in market_index_payloads.items()
    }
    market_member_history_by_index = {
        key: payload.get("member_history", [])
        for key, payload in market_index_payloads.items()
    }

    member_identity_records = {}
    all_official_member_sets = {**official_sector_members, **market_index_members}
    for group_code, member_rows in all_official_member_sets.items():
        for member in member_rows:
            instrument = member.get("instrument") if isinstance(member.get("instrument"), dict) else member
            code = text_value(instrument.get("insCode") or member.get("insCode"))
            if not code:
                continue
            member_identity_records.setdefault(code, {
                "ins_code": code,
                "symbol": text_value(instrument.get("lVal18AFC") or member.get("lVal18AFC")),
                "market_group_code": text_value(instrument.get("cgrValCot") or member.get("cgrValCot")),
                "mapping_source": "ClosingPrice/GetIndexCompany membership",
            })
    identity_codes = sorted(set(selected_codes) | set(member_identity_records))
    official_member_instrument_details = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(
                fetch_identity,
                code,
                records.get(code) or member_identity_records.get(code) or {"ins_code": code},
                args.timeout,
            ): code
            for code in identity_codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code, item = future.result()
            item["official_index_sector_code"] = membership_to_group.get(code, "")
            item["official_index_member"] = bool(item["official_index_sector_code"])
            if item["official_index_member"] and item.get("sector_code") != item["official_index_sector_code"]:
                item["identity_membership_mismatch"] = True
            else:
                item["identity_membership_mismatch"] = False
            if code in selected_codes:
                fetched[code] = item
            if code in member_identity_records:
                official_member_instrument_details[code] = item
            if index % 50 == 0 or index == len(futures):
                print(f"official member and selected identity verification progress: {index}/{len(futures)}")

    official_member_share_changes = {}
    member_codes = sorted(member_identity_records)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(fetch_share_changes, code, args.timeout): code
            for code in member_codes
        }
        for index, future in enumerate(as_completed(futures), start=1):
            code, item = future.result()
            official_member_share_changes[code] = item
            if index % 50 == 0 or index == len(futures):
                print(f"official member share-change progress: {index}/{len(futures)}")

    catalogue_by_sector = {item["sector_code"]: item for item in catalogue}
    official_membership_counts = {
        code: int(row.get("member_count", 0))
        for code, row in histories.items()
    }
    selected_missing = sorted(
        code for code in selected_codes
        if not fetched.get(code, {}).get("sector_code")
    )
    selected_sector_codes = {
        fetched[code]["sector_code"] for code in selected_codes
        if fetched.get(code, {}).get("sector_code")
    }
    selected_groups_without_official_index = sorted(
        code for code in selected_sector_codes if code not in catalogue_by_sector
    ) if not args.classification_only else []
    selected_groups_with_history_failure = sorted(
        code for code in selected_sector_codes
        if code in catalogue_by_sector and histories.get(code, {}).get("history_status") != "ok"
    ) if not args.classification_only else []
    selected_groups_missing_official_index = sorted(
        set(selected_groups_without_official_index) | set(selected_groups_with_history_failure)
    )
    selected_membership_mismatches = sorted(
        code for code in selected_codes
        if fetched.get(code, {}).get("identity_membership_mismatch")
    )
    selected_not_in_official_membership = sorted(
        code for code in selected_codes
        if fetched.get(code, {}).get("sector_code") and not fetched.get(code, {}).get("official_index_member")
    )
    selected_coverage = (
        1.0 - len(selected_missing) / len(selected_codes)
        if selected_codes else 0.0
    )

    market_histories = {}
    if not args.classification_only:
        market_specs = (
            ("tedpix", MAIN_INDEX_CODE),
            ("equal_weight", EQUAL_WEIGHT_INDEX_CODE),
            ("price_weighted", PRICE_WEIGHTED_INDEX_CODE),
            ("price_equal_weight", PRICE_EQUAL_WEIGHT_INDEX_CODE),
        )
        for key, code in market_specs:
            payload = market_index_payloads.get(key, {})
            series = payload.get("index_history", [])
            source = payload.get("index_history_source") or payload.get("payload_source")
            if len(series) >= 2:
                market_histories[key] = {
                    "index_key": key,
                    "index_code": code,
                    "history_status": "ok",
                    "observation_count": len(series),
                    "first_date": series[0]["date"],
                    "last_date": series[-1]["date"],
                    "series": series,
                    "source": source,
                }
                continue
            try:
                market_histories[key] = fetch_market_index_history(key, code, args.timeout)
            except Exception as exc:
                market_histories[key] = {
                    "index_key": key, "index_code": code, "history_status": "fetch_error",
                    "observation_count": 0, "series": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }

    market_history_ok = (
        True if args.classification_only
        else bool(market_histories) and all(x.get("history_status") == "ok" for x in market_histories.values())
    )
    successful_history_count = sum(x.get("history_status") == "ok" for x in histories.values())
    status = classification_fetch_status(
        selected_coverage,
        selected_membership_mismatches,
        selected_groups_with_history_failure,
        market_history_ok,
        classification_only=args.classification_only,
    )

    for code, record in fetched.items():
        if not record.get("sector_code") and membership_to_group.get(code):
            sector_code = membership_to_group[code]
            record["sector_code"] = sector_code
            record["sector_name"] = catalogue_by_sector.get(sector_code, {}).get("sector_name_official", "")
            record["official_index_sector_code"] = sector_code
            record["official_index_member"] = True
            record["mapping_source"] = "ClosingPrice/GetIndexCompany membership"

    report = {
        "schema_version": 2,
        "source": "TSETMC official CDN API",
        "dataset_revision": args.dataset_revision,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "counts": {
            "eligible_instruments": len(all_records),
            "selected_workbooks": len(selected_codes),
            "selected_workbooks_outside_eligible_classification": len(all_selected_codes - set(all_records)),
            "selected_workbooks_with_sector_code": len(selected_codes) - len(selected_missing),
            "selected_workbook_sector_coverage_pct": round(selected_coverage * 100, 4),
            "selected_workbooks_in_official_index_membership": len(selected_codes) - len(selected_not_in_official_membership),
            "selected_workbooks_not_in_official_index_membership": len(selected_not_in_official_membership),
            "selected_membership_mismatch_count": len(selected_membership_mismatches),
            "official_industry_index_count": len(catalogue),
            "official_index_member_total": sum(official_membership_counts.values()),
            "official_index_unique_member_count": len(membership_to_group),
            "official_industry_histories_successful": successful_history_count,
            "official_industry_histories_total": len(histories),
            "selected_groups_without_official_index_count": len(selected_groups_without_official_index),
            "selected_groups_with_history_failure_count": len(selected_groups_with_history_failure),
            "market_index_histories_ok": market_history_ok,
        },
        "classification_semantics": {
            "sector_code_field": "sector.cSecVal",
            "sector_name_field": "sector.lSecVal",
            "market_group_field": "cgrValCot",
            "official_membership_endpoint": "ClosingPrice/GetIndexCompany/{index_code}",
            "member_history_field": "relatedCompanyThirtyDayHistory",
            "official_index_history_field": "indexHistory",
            "identity_endpoint": "Instrument/GetInstrumentIdentity/{ins_code}",
            "note": "cgrValCot is a market/trading group code and is not an industry code.",
        },
        "official_index_membership_counts": dict(sorted(official_membership_counts.items())),
        "selected_workbook_missing_sector_codes": selected_missing,
        "selected_groups_missing_official_index": selected_groups_missing_official_index,
        "selected_groups_without_official_index": selected_groups_without_official_index,
        "selected_groups_with_history_failure": selected_groups_with_history_failure,
        "selected_membership_mismatches": selected_membership_mismatches,
        "selected_not_in_official_membership": selected_not_in_official_membership,
        "membership_ambiguous_codes": sorted(membership_ambiguous_codes),
        "instruments": fetched,
        "official_member_instrument_details": official_member_instrument_details,
        "official_member_instrument_detail_count": len(official_member_instrument_details),
        "official_member_share_count_coverage": sum(
            1 for item in official_member_instrument_details.values()
            if payload_number(item.get("shares_outstanding")) is not None
        ),
        "official_member_share_changes": official_member_share_changes,
        "official_member_share_change_event_count": sum(
            item.get("event_count", 0) for item in official_member_share_changes.values()
        ),
        "official_member_share_change_fetch_success_count": sum(
            item.get("status") == "ok" for item in official_member_share_changes.values()
        ),
        "official_index_catalogue": catalogue,
        "official_sector_members": official_sector_members,
        "related_company_thirty_day_history": member_history_by_group,
        "official_industry_index_histories": histories,
        "official_market_index_histories": market_histories,
        "official_market_index_members": market_index_members,
        "related_market_index_thirty_day_history": market_member_history_by_index,
        "official_market_index_membership_status": {
            key: {
                "status": payload.get("membership_status", "not_requested"),
                "member_count": payload.get("member_count", 0),
                "member_history_count": payload.get("member_history_count", 0),
                "index_code": payload.get("index_code", ""),
                "error": payload.get("error"),
            }
            for key, payload in market_index_payloads.items()
        },
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "status": status,
        "counts": report["counts"],
        "selected_groups_missing_official_index": selected_groups_missing_official_index,
        "selected_membership_mismatches": selected_membership_mismatches,
        "selected_not_in_official_membership": selected_not_in_official_membership,
        "failed_official_histories": [
            code for code, row in histories.items() if row.get("history_status") != "ok"
        ],
    }, ensure_ascii=False, indent=2))
    if status != "pass":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
