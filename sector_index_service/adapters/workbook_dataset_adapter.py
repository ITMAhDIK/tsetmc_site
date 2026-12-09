from __future__ import annotations

import json
from bisect import bisect_left
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction, CorporateActionType
from ..engine.index_calculator import DailyObservation


_ID_SUFFIX = re.compile(r"_([0-9]{8,})\.xlsx$", re.IGNORECASE)
_ACTION_TYPES = {
    "cash_dividend": CorporateActionType.CASH_DIVIDEND,
    "dividend": CorporateActionType.CASH_DIVIDEND,
    "capital_increase": CorporateActionType.CAPITAL_INCREASE,
    "stock_split": CorporateActionType.STOCK_SPLIT,
    "bonus_issue": CorporateActionType.BONUS_ISSUE,
    "rights_issue": CorporateActionType.RIGHTS_ISSUE,
    "share_count_change": CorporateActionType.SHARE_COUNT_CHANGE,
    "issued_shares_increase": CorporateActionType.SHARE_COUNT_CHANGE,
    "issued_shares_decrease": CorporateActionType.SHARE_COUNT_CHANGE,
    "capital_decrease": CorporateActionType.SHARE_COUNT_CHANGE,
    "price_adjustment": CorporateActionType.PRICE_ADJUSTMENT,
}


class WorkbookDatasetError(ValueError):
    pass


@dataclass(frozen=True)
class WorkbookGroupInputs:
    group_code: str
    observations: tuple[DailyObservation, ...]
    constituents: tuple[Constituent, ...]
    actions: tuple[CorporateAction, ...]
    warnings: tuple[str, ...]
    membership_basis: str = "current_sector_reference_snapshot"
    historical_membership_ready: bool = False
    total_return_ready: bool = False


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.year >= 1600:
            return parsed.date().isoformat()
    except ValueError:
        pass
    return None


def _jalali_to_iso(value: Any) -> str | None:
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    raw = str(value or "").strip()
    if not raw:
        return None
    digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    raw = raw.translate(digit_map).replace("-", "/")
    match = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", raw)
    if not match:
        return _iso(raw)
    jy, jm, jd = map(int, match.groups())
    if not (1 <= jm <= 12 and 1 <= jd <= (31 if jm <= 6 else 30)):
        return None
    jy += 1595
    days = -355668 + (365 * jy) + (jy // 33 * 8) + ((jy % 33 + 3) // 4) + jd
    if jm < 7:
        days += (jm - 1) * 31
    else:
        days += ((jm - 7) * 30) + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        gy += 100 * ((days - 1) // 36524)
        days = (days - 1) % 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    month_lengths = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    while gm <= 12 and gd > month_lengths[gm - 1]:
        gd -= month_lengths[gm - 1]
        gm += 1
    if gm > 12:
        return None
    return date(gy, gm, gd).isoformat()


def _read_verified_price_gaps(workbook, warnings: list[str], instrument_id: str) -> tuple[tuple[str, str], ...]:
    if "data_gaps" not in workbook.sheetnames:
        return ()
    ws = workbook["data_gaps"]
    headers, indexes = _sheet_headers(ws)
    required = {"date_from", "date_to", "field", "reason", "attempted_resolution", "endpoint"}
    if not required.issubset(indexes):
        warnings.append(f"{instrument_id}: data_gaps sheet lacks price-gap evidence columns")
        return ()
    max_column = max(indexes[name] for name in required) + 1
    intervals = set()
    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        field = str(row[indexes["field"]] or "").strip().lower()
        reason = str(row[indexes["reason"]] or "").strip().lower()
        resolution = str(row[indexes["attempted_resolution"]] or "").strip().lower()
        endpoint = str(row[indexes["endpoint"]] or "").strip().lower()
        if (
            "price" not in field
            or reason != "no_price_record_for_date"
            or "prev_close_price" not in resolution
            or endpoint != "closing_price_daily_list"
        ):
            continue
        start = _jalali_to_iso(row[indexes["date_from"]])
        end = _jalali_to_iso(row[indexes["date_to"]])
        if start and end and start <= end:
            intervals.add((start, end))
    if intervals:
        warnings.append(
            f"{instrument_id}: {len(intervals)} explicit no-price-record interval(s) include a separate previous-close reference; "
            "carried values will be flagged stale and limited to 3 consecutive group sessions"
        )
    return tuple(sorted(intervals))


def _positive(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if result <= 0 or result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _instrument_id(path: Path, metadata: dict[str, str]) -> str:
    value = str(metadata.get("ins_code") or "").strip()
    if value:
        return value
    match = _ID_SUFFIX.search(path.name)
    return match.group(1) if match else ""


def _sheet_headers(ws) -> tuple[list[str], dict[str, int]]:
    values = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    headers = [str(value).strip() if value is not None else "" for value in values]
    return headers, {name: index for index, name in enumerate(headers) if name}


def _metadata(workbook) -> dict[str, str]:
    if "metadata" not in workbook.sheetnames:
        return {}
    result = {}
    ws = workbook["metadata"]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if len(row) >= 2 and row[0] is not None:
            result[str(row[0]).strip()] = str(row[1] or "").strip()
    return result


def _read_price_history(ws, warnings: list[str], instrument_id: str) -> dict[str, float]:
    headers, indexes = _sheet_headers(ws)
    required = {"date_gregorian", "price", "price_date"}
    if not required.issubset(indexes):
        raise WorkbookDatasetError(
            f"{instrument_id}: holdings_history missing columns {sorted(required - set(indexes))}"
        )
    max_column = max(indexes[name] for name in required) + 1
    prices: dict[str, set[float]] = defaultdict(set)
    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        day = _iso(row[indexes["date_gregorian"]]) if indexes["date_gregorian"] < len(row) else None
        price_day = _iso(row[indexes["price_date"]]) if indexes["price_date"] < len(row) else None
        price = _positive(row[indexes["price"]]) if indexes["price"] < len(row) else None
        if price is None or day is None or price_day is None:
            continue
        if day != price_day:
            warnings.append(f"{instrument_id}/{day}: price_date {price_day} is not same-day; ignored")
            continue
        prices[day].add(round(price, 8))
    result = {}
    for day, values in sorted(prices.items()):
        if len(values) != 1:
            warnings.append(f"{instrument_id}/{day}: conflicting daily prices {sorted(values)}")
            continue
        result[day] = next(iter(values))
    return result



def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in {"1", "true", "yes", "y"}


def _read_official_price_history(
    ws, warnings: list[str], instrument_id: str
) -> dict[str, float]:
    """Read the Provider's dedicated raw TSETMC daily-price sheet.

    Only an explicitly observed, traded, raw-unadjusted official p_closing
    from ClosingPrice/GetClosingPriceDailyList is eligible as a fresh close.
    A no_trade_reference row is evidence of a reference value, not a new
    traded-price observation; it remains excluded unless a separate approved
    no-trade methodology is introduced.
    """
    headers, indexes = _sheet_headers(ws)
    required = {
        "ins_code", "date_gregorian", "date_jalali", "p_closing",
        "is_trading_day", "price_basis", "source_endpoint", "data_status",
    }
    missing = sorted(required - set(indexes))
    if missing:
        raise WorkbookDatasetError(
            f"{instrument_id}: prices sheet missing required official-price columns {missing}"
        )
    max_column = max(indexes[name] for name in required) + 1
    prices: dict[str, Counter] = defaultdict(Counter)
    rejected: Counter[str] = Counter()

    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        if not any(value is not None and value != "" for value in row):
            continue

        row_id = str(row[indexes["ins_code"]] or "").strip()
        if row_id != instrument_id:
            rejected["instrument_id_mismatch"] += 1
            continue

        day = _iso(row[indexes["date_gregorian"]])
        jalali_day = _jalali_to_iso(row[indexes["date_jalali"]])
        if day is None or jalali_day is None:
            rejected["invalid_date"] += 1
            continue
        if day != jalali_day:
            rejected["jalali_gregorian_date_mismatch"] += 1
            continue

        basis = str(row[indexes["price_basis"]] or "").strip().lower()
        if basis != "raw_unadjusted_official_close":
            rejected["unsupported_price_basis"] += 1
            continue

        endpoint = str(row[indexes["source_endpoint"]] or "").strip().lower()
        if endpoint != "closingprice/getclosingpricedailylist":
            rejected["unexpected_source_endpoint"] += 1
            continue

        status = str(row[indexes["data_status"]] or "").strip().lower()
        is_trading_day = _flag(row[indexes["is_trading_day"]])
        if status != "observed" or not is_trading_day:
            if status == "no_trade_reference" or not is_trading_day:
                rejected["no_trade_reference"] += 1
            else:
                rejected["unverified_data_status"] += 1
            continue

        close = _positive(row[indexes["p_closing"]])
        if close is None:
            rejected["invalid_or_nonpositive_p_closing"] += 1
            continue
        prices[day][round(close, 8)] += 1

    result: dict[str, float] = {}
    conflicts = 0
    duplicates = sum(
        max(0, count - 1)
        for values in prices.values()
        for count in values.values()
    )
    for day, values in sorted(prices.items()):
        if len(values) != 1:
            conflicts += 1
            continue
        result[day] = next(iter(values))

    if rejected:
        warnings.append(
            f"{instrument_id}: dedicated prices sheet rejected rows by reason "
            f"{dict(sorted(rejected.items()))}"
        )
    if conflicts:
        warnings.append(
            f"{instrument_id}: dedicated prices sheet has {conflicts} conflicting same-day close date(s); excluded"
        )
    if duplicates:
        warnings.append(
            f"{instrument_id}: dedicated prices sheet removed {duplicates} identical duplicate row(s)"
        )
    return result


def _read_share_history(
    ws, warnings: list[str], instrument_id: str
) -> tuple[dict[str, float], set[str]]:
    headers, indexes = _sheet_headers(ws)
    required = {"date_gregorian", "total_company_shares"}
    if not required.issubset(indexes):
        raise WorkbookDatasetError(
            f"{instrument_id}: company_history missing columns {sorted(required - set(indexes))}"
        )
    max_column = max(indexes[name] for name in required) + 1
    shares: dict[str, set[float]] = defaultdict(set)
    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        day = _iso(row[indexes["date_gregorian"]]) if indexes["date_gregorian"] < len(row) else None
        amount = _positive(row[indexes["total_company_shares"]]) if indexes["total_company_shares"] < len(row) else None
        if day is not None and amount is not None:
            shares[day].add(round(amount, 8))
    result = {}
    conflicts: set[str] = set()
    for day, values in sorted(shares.items()):
        if len(values) != 1:
            warnings.append(f"{instrument_id}/{day}: conflicting issued-share counts {sorted(values)}")
            conflicts.add(day)
            continue
        result[day] = next(iter(values))
    return result, conflicts


def _align_shares_asof(
    prices: dict[str, float],
    share_history: dict[str, float],
    conflicting_share_dates: set[str],
) -> dict[str, float]:
    """Carry the latest unambiguous issued-share count forward to each price date.

    A conflicting share-count snapshot invalidates the prior as-of value from that
    date until a later unambiguous share-count observation is available.
    """
    share_dates = sorted(set(share_history) | set(conflicting_share_dates))
    result: dict[str, float] = {}
    cursor = 0
    current_shares: float | None = None
    for price_day in sorted(prices):
        while cursor < len(share_dates) and share_dates[cursor] <= price_day:
            share_day = share_dates[cursor]
            current_shares = (
                None if share_day in conflicting_share_dates
                else share_history.get(share_day)
            )
            cursor += 1
        if current_shares is not None:
            result[price_day] = current_shares
    return result


def _read_verified_actions(ws, instrument_id: str, warnings: list[str]) -> tuple[CorporateAction, ...]:
    headers, indexes = _sheet_headers(ws)
    required = {"action_type", "effective_date_gregorian", "verification_status"}
    if not required.issubset(indexes):
        warnings.append(f"{instrument_id}: corporate_actions schema is incomplete")
        return ()
    actions = []
    max_column = max(indexes.values()) + 1
    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        if not any(value is not None and value != "" for value in row):
            continue
        action_name = str(row[indexes["action_type"]] or "").strip().lower()
        status = str(row[indexes["verification_status"]] or "").strip().lower()
        action_type = _ACTION_TYPES.get(action_name)
        day = _iso(row[indexes["effective_date_gregorian"]])
        if action_type is None or day is None:
            warnings.append(f"{instrument_id}: unmapped corporate action {action_name!r}")
            continue
        if status not in {"verified", "confirmed", "approved"}:
            warnings.append(
                f"{instrument_id}/{day}: corporate action {action_name} is not independently verified ({status or 'missing status'})"
            )
            continue
        multiplier = 1.0
        if action_type in {
            CorporateActionType.CAPITAL_INCREASE, CorporateActionType.STOCK_SPLIT,
            CorporateActionType.BONUS_ISSUE, CorporateActionType.RIGHTS_ISSUE,
            CorporateActionType.SHARE_COUNT_CHANGE, CorporateActionType.PRICE_ADJUSTMENT,
        }:
            multiplier = (
                _positive(row[indexes["share_ratio_new_over_old"]])
                if "share_ratio_new_over_old" in indexes else None
            )
            if multiplier is None:
                warnings.append(f"{instrument_id}/{day}: {action_name} has no valid new/old share ratio")
                continue
        cash = 0.0
        for field in ("cash_per_share", "dividend_per_share", "cash_dividend_per_share"):
            if field in indexes:
                cash = _positive(row[indexes[field]]) or 0.0
                break
        if action_type == CorporateActionType.CASH_DIVIDEND and cash <= 0:
            warnings.append(f"{instrument_id}/{day}: verified cash dividend has no positive per-share amount")
            continue
        source = None
        for field in ("source_url", "source", "detail"):
            if field in indexes and row[indexes[field]]:
                source = str(row[indexes[field]]).strip()
                break
        actions.append(CorporateAction(
            instrument_id, day, action_type, multiplier, cash, True, source, source
        ))
    return tuple(actions)


def load_workbook_dataset(
    dataset_root: str | Path,
    sector_reference_path: str | Path,
    group_codes: set[str] | None = None,
) -> dict[str, WorkbookGroupInputs]:
    """Load validated daily prices and issued shares from the designated workbook dataset.

    Prices are deduplicated across repeated holder rows and are accepted only when
    price_date equals date_gregorian. Issued shares are carried forward from the latest
    unambiguous company_history observation on or before each price date; conflicts
    invalidate the as-of value until a later unambiguous count. Group membership is explicitly
    labelled as a current-sector snapshot and is not certified historical membership.
    """
    root = Path(dataset_root)
    reference_path = Path(sector_reference_path)
    if not root.is_dir():
        raise FileNotFoundError(str(root))
    if not reference_path.is_file():
        raise FileNotFoundError(str(reference_path))
    payload = json.loads(reference_path.read_text(encoding="utf-8"))
    instruments = payload.get("instruments", {})
    if not isinstance(instruments, dict):
        raise WorkbookDatasetError("sector reference instruments must be an object")
    sector_by_id = {}
    for key, row in instruments.items():
        if not isinstance(row, dict):
            continue
        ins_code = str(row.get("ins_code") or key).strip()
        group_code = str(row.get("cSecVal") or "").strip()
        if ins_code and group_code:
            sector_by_id[ins_code] = {
                "group_code": group_code,
                "source": str(row.get("mapping_source") or "sector_reference"),
            }

    per_group: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for path in sorted(root.glob("*.xlsx")):
        if path.name == "instrument_classification.xlsx" or path.name.startswith("~$"):
            continue
        match = _ID_SUFFIX.search(path.name)
        if not match:
            continue
        instrument_id = match.group(1)
        warnings: list[str] = []
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            metadata = _metadata(workbook)
            reference_row = sector_by_id.get(instrument_id)
            reference_group = reference_row.get("group_code") if reference_row else None
            metadata_group = str(
                metadata.get("cSecVal") or metadata.get("group_code") or metadata.get("sector_code") or ""
            ).strip()
            group_code = reference_group or metadata_group
            if not group_code or (group_codes is not None and group_code not in group_codes):
                continue
            membership_source = (
                reference_row.get("source", "sector_reference") if reference_group else "workbook_metadata"
            )
            verified_price_gaps = _read_verified_price_gaps(workbook, warnings, instrument_id)
            if membership_source == "workbook_metadata":
                warnings.append(
                    f"{instrument_id}: group code sourced from explicit workbook metadata field, not the enriched sector reference"
                )
            elif membership_source == "tsetmc_current_instrument_metadata":
                warnings.append(
                    f"{instrument_id}: group code sourced from current TSETMC metadata; this is not historical membership evidence"
                )
            if "holdings_history" not in workbook.sheetnames or "company_history" not in workbook.sheetnames:
                raise WorkbookDatasetError(f"{instrument_id}: required history worksheet is missing")
            if "prices" in workbook.sheetnames:
                # Prefer the Provider's dedicated, provenance-labelled daily-price
                # projection. Do not fall back to shareholder-row prices when this
                # sheet exists but has no usable observations: that would conceal a
                # broken or incomplete official-price export.
                prices = _read_official_price_history(
                    workbook["prices"], warnings, instrument_id
                )
            else:
                # Backward compatibility for the owner-selected legacy 47-file
                # shareholder-history sample, which predates the dedicated prices
                # worksheet. This path is not a complete daily-price archive.
                warnings.append(
                    f"{instrument_id}: prices worksheet absent; using legacy "
                    "holdings_history.price observations only"
                )
                prices = _read_price_history(
                    workbook["holdings_history"], warnings, instrument_id
                )
            share_history, conflicting_share_dates = _read_share_history(
                workbook["company_history"], warnings, instrument_id
            )
            shares_asof = _align_shares_asof(prices, share_history, conflicting_share_dates)
            common = set(shares_asof)
            if not common:
                warnings.append(f"{instrument_id}: no price dates have a valid as-of issued-share count")
            actions = (
                _read_verified_actions(workbook["corporate_actions"], instrument_id, warnings)
                if "corporate_actions" in workbook.sheetnames else ()
            )
            per_group[group_code][instrument_id] = {
                "prices": prices, "shares": shares_asof, "common_dates": common,
                "actions": actions, "warnings": warnings, "filename": path.name,
                "membership_source": membership_source,
                "verified_price_gaps": verified_price_gaps,
            }
        finally:
            workbook.close()

    output: dict[str, WorkbookGroupInputs] = {}
    for group_code, records in sorted(per_group.items()):
        if not records:
            continue

        # Do not require one date shared by every instrument. A group can have
        # staggered price-history starts (e.g. later listings or partial history).
        # Each instrument enters only on its first date with both a valid close
        # and an as-of share count. The resulting history is explicitly provisional:
        # this does not prove that the instrument actually joined the sector then.
        usable = {
            instrument_id: record
            for instrument_id, record in records.items()
            if record["common_dates"]
        }
        warnings = []
        for instrument_id, record in sorted(records.items()):
            warnings.extend(record["warnings"])
            if not record["common_dates"]:
                warnings.append(
                    f"{instrument_id}: excluded from calculation because no price date has an unambiguous as-of issued-share count"
                )
        if not usable:
            warnings.append(
                f"group {group_code}: no instrument has a usable same-day price and as-of share observation"
            )
            output[group_code] = WorkbookGroupInputs(
                group_code, (), (), tuple(), tuple(warnings),
            )
            continue

        first_dates = {
            instrument_id: min(record["common_dates"])
            for instrument_id, record in usable.items()
        }
        base_date = min(first_dates.values())
        if len(set(first_dates.values())) > 1:
            warnings.append(
                f"group {group_code}: staggered constituent history starts; "
                "per-instrument starts are provisional and are not historical membership evidence"
            )

        observations = []
        constituents = []
        actions = []
        group_calendar = sorted({
            day for record in usable.values() for day in record["common_dates"]
        })
        for instrument_id, record in sorted(usable.items()):
            member_start = first_dates[instrument_id]
            constituents.append(Constituent(instrument_id, group_code, member_start))
            for day in sorted(record["common_dates"]):
                if day >= member_start:
                    observations.append(DailyObservation(
                        instrument_id, day, record["prices"][day], record["shares"][day]
                    ))

            # The workbook gap register explicitly records dates with no price row
            # while stating that prev_close_price is available separately. On those
            # exact group sessions, carry the last valid close/share snapshot and
            # mark it as source-gap-verified (never as an ordinary fresh price).
            common_dates = sorted(record["common_dates"])
            for gap_start, gap_end in record.get("verified_price_gaps", ()):
                gap_sessions = [
                    day for day in group_calendar
                    if day >= max(member_start, gap_start)
                    and day <= gap_end
                    and day not in record["common_dates"]
                ]
                for day in gap_sessions[:3]:
                    previous_index = bisect_left(common_dates, day) - 1
                    if previous_index < 0:
                        continue
                    previous_day = common_dates[previous_index]
                    observations.append(DailyObservation(
                        instrument_id, day, record["prices"][previous_day], record["shares"][previous_day],
                        eligible=True, stale=True, carried_forward=True, source_gap_verified=True,
                    ))
                if len(gap_sessions) > 3:
                    warnings.append(
                        f"{instrument_id}: verified no-price gap {gap_start}..{gap_end} spans "
                        f"{len(gap_sessions)} group sessions; only the first 3 are carried and "
                        "the calculation must fail closed on the fourth session"
                    )

            actions.extend(
                action for action in record["actions"]
                if action.effective_date >= member_start
            )

        output[group_code] = WorkbookGroupInputs(
            group_code=group_code,
            observations=tuple(sorted(observations, key=lambda row: (row.date, row.instrument_id))),
            constituents=tuple(constituents),
            actions=tuple(sorted(actions, key=lambda row: (row.effective_date, row.instrument_id))),
            warnings=tuple(warnings),
            membership_basis=(
                "current_sector_metadata_or_reference_snapshot_with_staggered_history_starts"
                if any(record.get("membership_source") in ("workbook_metadata", "tsetmc_current_instrument_metadata") for record in usable.values())
                else "current_sector_reference_snapshot_with_staggered_history_starts"
            ),
            historical_membership_ready=False,
            total_return_ready=False,
        )
    return output
