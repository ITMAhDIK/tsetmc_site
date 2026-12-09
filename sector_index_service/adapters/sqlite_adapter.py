from __future__ import annotations

import json
import math
import os
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from bisect import bisect_right
from typing import Any

from ..engine.index_calculator import DailyObservation
from ..api import calculate_sector_indices, calculate_sector_price_indices
from ..models.index import IndexSeries
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction, CorporateActionType
from .phase2_event_adapter import apply_phase2_events


class DataAdapterError(ValueError):
    """Raised when source data cannot be mapped without guessing."""


@dataclass(frozen=True)
class LoadedIndexInputs:
    group_code: str
    observations: tuple[DailyObservation, ...]
    constituents: tuple[Constituent, ...]
    actions: tuple[CorporateAction, ...]
    warnings: tuple[str, ...]
    membership_basis: str = "current_snapshot"
    total_return_ready: bool = False
    unmapped_action_count: int = 0


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _choose(columns: set[str], names: tuple[str, ...]) -> str | None:
    return next((name for name in names if name in columns), None)


def _rows(conn: sqlite3.Connection, table: str, selected: list[str]) -> list[sqlite3.Row]:
    quoted = ", ".join('"' + name.replace('"', '""') + '"' for name in selected)
    table_q = '"' + table.replace('"', '""') + '"'
    return list(conn.execute(f"SELECT {quoted} FROM {table_q}"))


def _positive(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise DataAdapterError(f"{label} is missing or not numeric: {value!r}")
    if not math.isfinite(result) or result <= 0:
        raise DataAdapterError(f"{label} must be finite and positive: {value!r}")
    return result


def _read_reference(path: str | None) -> dict[str, dict[str, str]]:
    if not path:
        return {}
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(str(file_path))
    payload = json.loads(file_path.read_text(encoding="utf-8"))
    instruments = payload.get("instruments", {})
    if not isinstance(instruments, dict):
        raise DataAdapterError("reference instruments must be an object")
    result = {}
    for key, row in instruments.items():
        if isinstance(row, dict):
            instrument_id = str(row.get("ins_code") or key).strip()
            if instrument_id:
                result[instrument_id] = {
                    "cSecVal": str(row.get("cSecVal") or "").strip(),
                    "symbol": str(row.get("symbol") or "").strip(),
                }
    return result


def _verified(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "verified", "confirmed", "approved"}


def _action_type(value: Any) -> CorporateActionType | None:
    normalized = str(value or "").strip().lower()
    mapping = {
        "cash_dividend": CorporateActionType.CASH_DIVIDEND,
        "dividend": CorporateActionType.CASH_DIVIDEND,
        "stock_split": CorporateActionType.STOCK_SPLIT,
        "split": CorporateActionType.STOCK_SPLIT,
        "bonus_issue": CorporateActionType.BONUS_ISSUE,
        "capital_increase": CorporateActionType.CAPITAL_INCREASE,
        "rights_issue": CorporateActionType.RIGHTS_ISSUE,
        "share_count_change": CorporateActionType.SHARE_COUNT_CHANGE,
    }
    return mapping.get(normalized)


def load_group_inputs(
    db_path: str,
    group_code: str,
    reference_path: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    audit_report: dict[str, Any] | None = None,
    certify_total_return_history: bool = False,
) -> LoadedIndexInputs:
    """Load audited SQLite inputs without mutating the source.

    Shares are carried forward only from the latest observation on or before a
    trading date. Current sector classifications are explicitly labelled as a
    snapshot; this adapter does not invent historical group membership.
    """
    if not group_code:
        raise DataAdapterError("group_code is required")
    if start_date:
        date.fromisoformat(start_date)
    if end_date:
        date.fromisoformat(end_date)
    if start_date and end_date and end_date < start_date:
        raise DataAdapterError("end_date cannot precede start_date")
    absolute = os.path.abspath(db_path)
    if not os.path.isfile(absolute):
        raise FileNotFoundError(absolute)
    if audit_report is not None:
        if not audit_report.get("read_only") or audit_report.get("database") != os.path.basename(absolute):
            raise DataAdapterError("Phase 0 audit report does not match this read-only source database")
        contract = audit_report.get("phase1_input_contract", {})
        if not contract.get("price_indices_structurally_loadable"):
            raise DataAdapterError("Phase 0 audit contract does not declare price-index inputs structurally loadable")
        if not any(str(group.get("cSecVal")) == str(group_code) for group in audit_report.get("groups", [])):
            raise DataAdapterError(f"group {group_code} is absent from the Phase 0 audit report")
    uri = Path(absolute).as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )}
        reference = _read_reference(reference_path)

        if "trading_days" not in tables:
            raise DataAdapterError("required price table trading_days is missing")
        price_cols = _columns(conn, "trading_days")
        price_id = _choose(price_cols, ("ins_code", "instrument_id"))
        price_date = _choose(price_cols, ("date", "trade_date"))
        price_close = _choose(price_cols, ("p_closing", "close", "closing_price"))
        if not all((price_id, price_date, price_close)):
            raise DataAdapterError("trading_days must expose instrument ID, date, and closing price")

        if "company_daily" not in tables:
            raise DataAdapterError("required historical share table company_daily is missing")
        share_cols = _columns(conn, "company_daily")
        share_id = _choose(share_cols, ("ins_code", "instrument_id"))
        share_date = _choose(share_cols, ("date", "effective_date"))
        share_value = _choose(share_cols, ("total_company_shares", "total_shares"))
        if not all((share_id, share_date, share_value)):
            raise DataAdapterError("company_daily must expose instrument ID, date, and total company shares")

        # Reference-only IDs are reconciliation findings, not live constituents.
        # Apply reference classification only to instruments that exist in source
        # tables; never expand the calculation universe from the reference snapshot.
        database_ids: set[str] = set()
        for source_table in ("companies", "equity_universe", "trading_days", "company_daily"):
            if source_table not in tables:
                continue
            source_cols = _columns(conn, source_table)
            source_id = _choose(source_cols, ("ins_code", "instrument_id"))
            if source_id:
                table_q = '"' + source_table.replace('"', '""') + '"'
                id_q = '"' + source_id.replace('"', '""') + '"'
                database_ids.update(
                    str(row[0]).strip() for row in conn.execute(
                        f"SELECT DISTINCT {id_q} FROM {table_q} WHERE {id_q} IS NOT NULL"
                    ) if str(row[0]).strip()
                )

        sector_by_id: dict[str, str] = {}
        sector_source = None
        if "equity_universe" in tables:
            cols = _columns(conn, "equity_universe")
            id_col = _choose(cols, ("ins_code", "instrument_id"))
            group_col = _choose(cols, ("cSecVal", "sector_code"))
            if id_col and group_col:
                for row in _rows(conn, "equity_universe", [id_col, group_col]):
                    if row[id_col] is not None and row[group_col] is not None:
                        sector_by_id[str(row[id_col]).strip()] = str(row[group_col]).strip()
                sector_source = "equity_universe"
        for instrument_id, row in reference.items():
            if instrument_id in database_ids and row["cSecVal"]:
                sector_by_id.setdefault(instrument_id, row["cSecVal"])
        selected_ids = {instrument_id for instrument_id, code in sector_by_id.items() if code == str(group_code)}
        historical_memberships = None
        membership_basis = "current_snapshot"
        if "sector_index_constituents" in tables:
            history_columns = _columns(conn, "sector_index_constituents")
            required_history_columns = {
                "index_id", "ins_code", "group_code", "valid_from", "valid_to",
                "eligible", "exclusion_reason",
            }
            missing_history_columns = sorted(required_history_columns - history_columns)
            if missing_history_columns:
                raise DataAdapterError(
                    "sector_index_constituents is missing required Phase 2 columns: "
                    + ", ".join(missing_history_columns)
                )
            if audit_report is not None:
                phase2_contract = audit_report.get("phase2_input_contract", {})
                membership_contract = phase2_contract.get("membership_history")
                if membership_contract is not None and not membership_contract.get("ready"):
                    raise DataAdapterError("Phase 0 audit does not declare Phase 2 membership history structurally ready")
            history_rows = list(conn.execute("""
                SELECT ins_code, group_code, valid_from, valid_to, eligible, exclusion_reason
                FROM sector_index_constituents
                WHERE index_id=? AND group_code=? AND valid_from<=?
                  AND (valid_to IS NULL OR valid_to>=?)
                ORDER BY valid_from, ins_code
            """, (f"sector:{group_code}", str(group_code), end_date or "9999-12-31", start_date or "0001-01-01")))
            history_count = conn.execute(
                "SELECT COUNT(*) FROM sector_index_constituents"
            ).fetchone()[0]
            if history_rows:
                historical_memberships = tuple(
                    Constituent(str(row["ins_code"]), str(row["group_code"]), str(row["valid_from"]),
                                row["valid_to"], bool(row["eligible"]), row["exclusion_reason"])
                    for row in history_rows
                )
                selected_ids = {item.instrument_id for item in historical_memberships if item.eligible}
                membership_basis = "effective_dated_history"
            elif history_count:
                raise DataAdapterError(
                    f"historical membership table exists but has no valid intervals for group {group_code} in requested window"
                )
        if not selected_ids:
            raise DataAdapterError(f"no instruments found for group {group_code}")

        price_query = (
            f'SELECT "{price_id}" AS instrument_id, "{price_date}" AS date, '
            f'"{price_close}" AS close FROM "trading_days" '
            f'WHERE "{price_id}" IS NOT NULL AND "{price_date}" IS NOT NULL'
        )
        params: list[Any] = []
        if start_date:
            price_query += f' AND "{price_date}" >= ?'
            params.append(start_date)
        if end_date:
            price_query += f' AND "{price_date}" <= ?'
            params.append(end_date)
        price_query += f' ORDER BY "{price_date}", "{price_id}"'
        prices = list(conn.execute(price_query, params))
        selected_prices = [r for r in prices if str(r["instrument_id"]).strip() in selected_ids]
        if historical_memberships is not None:
            first_membership_date = min(item.effective_from for item in historical_memberships)
            selected_prices = [r for r in selected_prices if str(r["date"]) >= first_membership_date]
        observed_ids = {str(r["instrument_id"]).strip() for r in selected_prices}
        if not selected_prices:
            raise DataAdapterError(f"no price observations found for group {group_code}")
        missing_price_history = sorted(selected_ids - observed_ids)
        if missing_price_history:
            raise DataAdapterError(
                f"group members have no price history in the requested window: {missing_price_history}"
            )

        share_query = (
            f'SELECT "{share_id}" AS instrument_id, "{share_date}" AS date, '
            f'"{share_value}" AS shares FROM "company_daily" '
            f'WHERE "{share_id}" IS NOT NULL AND "{share_date}" IS NOT NULL '
            f'ORDER BY "{share_date}", "{share_id}"'
        )
        share_rows = list(conn.execute(share_query))
        shares_by_id: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for row in share_rows:
            instrument_id = str(row["instrument_id"]).strip()
            if instrument_id in selected_ids:
                shares_by_id[instrument_id].append(
                    (str(row["date"]), _positive(row["shares"], f"shares for {instrument_id}"))
                )
        share_dates: dict[str, list[str]] = {}
        for instrument_id, history in shares_by_id.items():
            history.sort(key=lambda item: item[0])
            dates = [item[0] for item in history]
            if len(dates) != len(set(dates)):
                raise DataAdapterError(f"duplicate share-count dates for {instrument_id}")
            share_dates[instrument_id] = dates

        price_keys: set[tuple[str, str]] = set()
        observations = []
        for row in selected_prices:
            instrument_id = str(row["instrument_id"]).strip()
            day = str(row["date"])
            date.fromisoformat(day)
            key = (instrument_id, day)
            if key in price_keys:
                raise DataAdapterError(f"duplicate price observation {instrument_id}/{day}")
            price_keys.add(key)
            close = _positive(row["close"], f"close for {instrument_id}/{day}")
            history = shares_by_id.get(instrument_id, [])
            history_dates = share_dates.get(instrument_id, [])
            position = bisect_right(history_dates, day) - 1
            if position < 0:
                raise DataAdapterError(f"no point-in-time share count for {instrument_id} on {day}")
            shares = history[position][1]
            observations.append(DailyObservation(instrument_id, day, close, shares))

        first_date_by_id: dict[str, str] = {}
        for item in observations:
            first_date_by_id[item.instrument_id] = min(
                first_date_by_id.get(item.instrument_id, item.date), item.date
            )
        if historical_memberships is not None:
            constituents = historical_memberships
            if set(first_date_by_id) - {item.instrument_id for item in constituents if item.eligible}:
                raise DataAdapterError("price universe contains instruments without an effective-dated membership interval")
        else:
            constituents = tuple(
                Constituent(instrument_id, str(group_code), first_date_by_id[instrument_id])
                for instrument_id in sorted(first_date_by_id)
            )
        warnings = [
            ("Membership is loaded from effective-dated Phase 2 history."
             if membership_basis == "effective_dated_history"
             else "Membership uses the current sector snapshot; historical group changes are not reconstructed."),
            f"Sector classification source: {sector_source or 'instrument_sectors.json/reference fallback'}.",
            "Share counts are carried forward from the latest dated company_daily record on or before each price date.",
        ]

        actions: list[CorporateAction] = []
        unmapped_actions = 0
        total_return_ready = False
        has_authoritative_dividend_source = False
        dividend_rows_seen = 0
        all_dividend_rows_verified = True
        dividend_rows_valid = True
        dividend_source = None
        for candidate in ("dividends", "cash_dividends"):
            if candidate not in tables:
                continue
            dividend_cols = _columns(conn, candidate)
            dividend_id = _choose(dividend_cols, ("ins_code", "instrument_id"))
            # A generic `date` column is not enough to establish an ex-date.
            dividend_date = _choose(dividend_cols, ("ex_date", "effective_date"))
            dividend_cash = _choose(dividend_cols, ("cash_per_share", "dividend_per_share", "amount_per_share"))
            dividend_verify = _choose(dividend_cols, ("verification_status", "verified", "status"))
            if all((dividend_id, dividend_date, dividend_cash, dividend_verify)):
                dividend_source = (candidate, dividend_id, dividend_date, dividend_cash, dividend_verify)
                has_authoritative_dividend_source = True
                break
        separate_dividend_rows = []
        separate_dividend_keys: set[tuple[str, str]] = set()
        if dividend_source:
            table_name, dividend_id, dividend_date, dividend_cash, dividend_verify = dividend_source
            has_authoritative_dividend_source = True
            table_q = '"' + table_name.replace('"', '""') + '"'
            for row in conn.execute(f'SELECT * FROM {table_q} ORDER BY "{dividend_date}"'):
                instrument_id = str(row[dividend_id] or "").strip()
                if instrument_id not in selected_ids:
                    continue
                key = (instrument_id, str(row[dividend_date]))
                if key in separate_dividend_keys:
                    raise DataAdapterError(f"duplicate dividend source row for {instrument_id}/{key[1]}")
                separate_dividend_keys.add(key)
                separate_dividend_rows.append(row)
                dividend_rows_seen += 1
                try:
                    date.fromisoformat(str(row[dividend_date]))
                    cash = _positive(row[dividend_cash], f"cash dividend for {instrument_id}")
                except (ValueError, DataAdapterError) as exc:
                    dividend_rows_valid = False
                    warnings.append(f"Dividend evidence for {instrument_id} on {row[dividend_date]} is invalid: {exc}")
                    continue
                verified = _verified(row[dividend_verify])
                if not verified:
                    all_dividend_rows_verified = False
                actions.append(CorporateAction(
                    instrument_id=instrument_id,
                    effective_date=str(row[dividend_date]),
                    action_type=CorporateActionType.CASH_DIVIDEND,
                    cash_per_share=cash,
                    verified=verified,
                    source=table_name,
                    reference=str(row["id"]) if "id" in row.keys() and row["id"] is not None else None,
                ))
        if "corporate_actions" in tables:
            cols = _columns(conn, "corporate_actions")
            id_col = _choose(cols, ("ins_code", "instrument_id"))
            date_col = _choose(cols, ("effective_date", "event_date", "date"))
            type_col = _choose(cols, ("action_type", "type", "event_type"))
            verify_col = _choose(cols, ("verification_status", "verified", "status"))
            old_col = _choose(cols, ("old_total_shares", "old_shares"))
            new_col = _choose(cols, ("new_total_shares", "new_shares"))
            cash_col = _choose(cols, ("cash_per_share", "dividend_per_share"))
            if (
                id_col and date_col in {"effective_date", "ex_date"}
                and type_col and verify_col and cash_col
            ):
                has_authoritative_dividend_source = True
            if id_col and date_col and type_col:
                query = f'SELECT * FROM "corporate_actions" ORDER BY "{date_col}"'
                for row in conn.execute(query):
                    instrument_id = str(row[id_col] or "").strip()
                    if instrument_id not in selected_ids:
                        continue
                    action_type = _action_type(row[type_col])
                    if action_type is None:
                        unmapped_actions += 1
                        continue
                    if action_type == CorporateActionType.CASH_DIVIDEND and (instrument_id, str(row[date_col])) in separate_dividend_keys:
                        continue
                    multiplier = 1.0
                    if action_type in {
                        CorporateActionType.STOCK_SPLIT, CorporateActionType.BONUS_ISSUE,
                        CorporateActionType.CAPITAL_INCREASE, CorporateActionType.RIGHTS_ISSUE,
                        CorporateActionType.SHARE_COUNT_CHANGE,
                    }:
                        if not old_col or not new_col or row[old_col] is None or row[new_col] is None:
                            raise DataAdapterError(
                                f"{action_type.value} for {instrument_id} lacks old/new total shares"
                            )
                        old_shares = _positive(row[old_col], "old_total_shares")
                        new_shares = _positive(row[new_col], "new_total_shares")
                        multiplier = new_shares / old_shares
                    cash = 0.0
                    verified = _verified(row[verify_col]) if verify_col else False
                    if action_type == CorporateActionType.CASH_DIVIDEND:
                        dividend_rows_seen += 1
                        # Never promote a generic event date to an ex/effective date.
                        if date_col not in {"effective_date", "ex_date"}:
                            dividend_rows_valid = False
                            all_dividend_rows_verified = False
                            warnings.append(
                                f"Cash-dividend evidence for {instrument_id} on {row[date_col]} "
                                "has no authoritative ex/effective-date column."
                            )
                            continue
                        try:
                            date.fromisoformat(str(row[date_col]))
                            if not cash_col:
                                raise DataAdapterError("cash-per-share field is missing")
                            cash = _positive(row[cash_col], "cash_per_share")
                        except (ValueError, DataAdapterError) as exc:
                            dividend_rows_valid = False
                            warnings.append(
                                f"Cash-dividend row for {instrument_id} on {row[date_col]} is invalid: {exc}"
                            )
                            continue
                        if not verified:
                            all_dividend_rows_verified = False
                    actions.append(CorporateAction(
                        instrument_id=instrument_id,
                        effective_date=str(row[date_col]),
                        action_type=action_type,
                        share_multiplier=multiplier,
                        cash_per_share=cash,
                        verified=verified,
                        source="corporate_actions",
                        reference=str(row["id"]) if "id" in cols and row["id"] is not None else None,
                    ))
        total_return_ready = bool(
            certify_total_return_history
            and has_authoritative_dividend_source
            and all_dividend_rows_verified
            and dividend_rows_valid
        )
        if certify_total_return_history and not total_return_ready:
            warnings.append(
                "Total Return certification was requested but failed closed: an authoritative "
                "effective/ex-date source with at least one valid, verified dividend row was not established."
            )
        observations_tuple, actions_tuple, phase2_warnings = apply_phase2_events(
            conn, str(group_code), selected_ids, observations, actions
        )
        observations = list(observations_tuple)
        actions = list(actions_tuple)
        warnings.extend(phase2_warnings)
        if unmapped_actions:
            warnings.append(f"{unmapped_actions} corporate-action rows have unrecognized types and were not mapped.")
        if not total_return_ready:
            warnings.append("Total Return remains blocked: schema presence and Phase 2 event rows do not certify complete, verified cash-dividend coverage.")
        return LoadedIndexInputs(str(group_code), tuple(observations), constituents, tuple(actions),
                                 tuple(warnings), membership_basis, total_return_ready, unmapped_actions)
    finally:
        conn.close()


def calculate_loaded_indices(inputs: LoadedIndexInputs) -> dict[str, IndexSeries]:
    """Calculate price-return series independently; require explicit certification for Total Return."""
    if inputs.unmapped_action_count:
        raise DataAdapterError(
            f"{inputs.unmapped_action_count} corporate-action rows are unmapped; refusing to omit possible return events"
        )
    if inputs.total_return_ready:
        calculated = calculate_sector_indices(
            inputs.group_code, inputs.observations, inputs.constituents, inputs.actions
        )
    else:
        # Unverified dividend notices are not price-return events. Keep verified
        # share-changing actions, and fail closed if any such action is unverified.
        price_actions = tuple(
            action for action in inputs.actions
            if action.action_type != CorporateActionType.CASH_DIVIDEND
        )
        calculated = calculate_sector_price_indices(
            inputs.group_code, inputs.observations, inputs.constituents, price_actions
        )
    reasons = ["production database identity and live-source audit have not been supplied",
               "price units and currency are not independently verified"]
    if inputs.membership_basis != "effective_dated_history":
        reasons.append("historical sector membership is not verified; calculation uses current snapshot")
    if not inputs.total_return_ready:
        reasons.append("complete verified cash-dividend history is not certified; Total Return is blocked")
    tagged = {}
    for code, series in calculated.items():
        points = tuple(
            replace(point, metadata={
                **dict(point.metadata or {}),
                "readiness_status": "provisional",
                "readiness_reasons": reasons,
                "membership_basis": inputs.membership_basis,
                "total_return_history_certified": bool(inputs.total_return_ready),
            })
            for point in series.points
        )
        tagged[code] = IndexSeries(series.definition, points)
    return tagged
