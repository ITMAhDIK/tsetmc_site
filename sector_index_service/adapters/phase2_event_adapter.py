from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date
from typing import Iterable

from ..engine.index_calculator import DailyObservation
from ..models.corporate_action import CorporateAction, CorporateActionType


_EVENT_ACTION_TYPES = {
    "capital_increase": CorporateActionType.CAPITAL_INCREASE,
    "stock_split": CorporateActionType.STOCK_SPLIT,
    "bonus_issue": CorporateActionType.BONUS_ISSUE,
    "share_count_change": CorporateActionType.SHARE_COUNT_CHANGE,
    "rights_issue": CorporateActionType.RIGHTS_ISSUE,
    "cash_dividend": CorporateActionType.CASH_DIVIDEND,
    "price_adjustment": CorporateActionType.PRICE_ADJUSTMENT,
}


def _verified(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "verified", "confirmed", "approved"}


def apply_phase2_events(
    conn: sqlite3.Connection,
    group_code: str,
    instrument_ids: set[str],
    observations: Iterable[DailyObservation],
    actions: Iterable[CorporateAction],
) -> tuple[tuple[DailyObservation, ...], tuple[CorporateAction, ...], tuple[str, ...]]:
    """Apply persisted Phase 2 events to the Phase 1 calculation inputs.

    Cash distributions are passed to the existing total-return engine (which does
    not apply them to price-return series). Halt intervals mark observations stale;
    the current engine deliberately fails closed until a suspension policy is approved.
    """
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='sector_index_events'"
    )}
    if not tables or not instrument_ids:
        return tuple(observations), tuple(actions), ()
    event_columns = {row[1] for row in conn.execute("PRAGMA table_info('sector_index_events')")}
    required_event_columns = {
        "event_id", "index_id", "ins_code", "event_type", "effective_date",
        "adjustment_factor", "source_reference", "metadata_json",
    }
    missing_event_columns = sorted(required_event_columns - event_columns)
    if missing_event_columns:
        raise ValueError(
            "sector_index_events is missing required Phase 2 columns: "
            + ", ".join(missing_event_columns)
        )
    rows = conn.execute("""
        SELECT index_id, ins_code, event_type, effective_date, adjustment_factor,
               source_reference, metadata_json
        FROM sector_index_events
        WHERE index_id LIKE ? ORDER BY effective_date, event_id
    """, (f"sector:{group_code}%",)).fetchall()

    merged_actions = list(actions)
    existing = {(a.instrument_id, a.effective_date, a.action_type) for a in merged_actions}
    halts: dict[str, list[tuple[str, str]]] = defaultdict(list)
    warnings: list[str] = []
    for row in rows:
        ins_code = str(row["ins_code"])
        if ins_code not in instrument_ids:
            continue
        event_type = str(row["event_type"])
        day = str(row["effective_date"])
        date.fromisoformat(day)
        if event_type in {"suspension", "resumption"}:
            halts[ins_code].append((day, event_type))
            continue
        action_type = _EVENT_ACTION_TYPES.get(event_type)
        if action_type is None:
            continue
        # A cash dividend belongs to a total-return index only. The calculation
        # engine receives it once and ignores cash distributions for price-return.
        if action_type == CorporateActionType.CASH_DIVIDEND and "total_return" not in str(row["index_id"]):
            continue
        key = (ins_code, day, action_type)
        if key in existing:
            continue
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            raise ValueError(f"invalid Phase 2 event metadata for {ins_code}/{day}")
        factor = float(row["adjustment_factor"] or 1.0)
        cash = float(metadata.get("cash_per_share") or 0.0) if action_type == CorporateActionType.CASH_DIVIDEND else 0.0
        if action_type == CorporateActionType.CASH_DIVIDEND and cash <= 0:
            raise ValueError(f"Phase 2 cash-dividend event lacks cash_per_share for {ins_code}/{day}")
        merged_actions.append(CorporateAction(
            instrument_id=ins_code,
            effective_date=day,
            action_type=action_type,
            share_multiplier=factor,
            cash_per_share=cash,
            verified=_verified(metadata.get("verified")),
            source="sector_index_events",
            reference=str(row["source_reference"] or ""),
        ))
        existing.add(key)

    status_by_id: dict[str, bool] = {}
    for ins_code, events in halts.items():
        events.sort(key=lambda item: item[0])
        suspended = False
        for day, kind in events:
            if kind == "suspension":
                suspended = True
            elif kind == "resumption":
                suspended = False
            status_by_id[f"{ins_code}|{day}"] = suspended

    output = []
    for observation in observations:
        suspended = False
        for (ins_code, day), status in sorted(
            ((key.split("|", 1)[0], key.split("|", 1)[1]), value)
            for key, value in status_by_id.items() if key.startswith(observation.instrument_id + "|")
        ):
            if day <= observation.date:
                suspended = status
        output.append(DailyObservation(
            observation.instrument_id, observation.date, observation.close, observation.shares,
            observation.eligible,
            observation.stale or suspended,
            observation.carried_forward if not suspended else False,
            observation.source_gap_verified if not suspended else False,
        ))
    if halts:
        warnings.append("Phase 2 suspension/resumption events were applied; suspended observations are flagged stale and block calculation under the current fail-closed policy.")
    return tuple(output), tuple(merged_actions), tuple(warnings)
