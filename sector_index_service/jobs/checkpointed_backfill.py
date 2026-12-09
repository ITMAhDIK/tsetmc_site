from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import asdict, replace
from datetime import date
from typing import Callable, Iterable

from ..engine.constituent_manager import constituents_on_date
from ..engine.incremental_calculator import (
    calculate_next_index_point, initialize_index_state,
)
from ..engine.index_calculator import DailyObservation
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from ..models.index import (
    IndexDefinition, IndexSeries, ReturnMethod, WeightingMethod,
)
from ..repositories.backfill_checkpoint_repository import BackfillCheckpointRepository
from ..repositories.constituent_repository import ConstituentRepository
from ..repositories.index_repository import IndexRepository


SERIES_SPECS = {
    "sector_cap_price": (WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
    "sector_equal_price": (WeightingMethod.EQUAL, ReturnMethod.PRICE),
    "sector_cap_total_return": (WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN),
    "sector_equal_total_return": (WeightingMethod.EQUAL, ReturnMethod.TOTAL_RETURN),
}


class BackfillStateError(RuntimeError):
    """Raised when a checkpoint cannot safely be resumed or rebuilt."""


def _action_payload(action: CorporateAction) -> dict:
    return {
        "instrument_id": action.instrument_id,
        "effective_date": action.effective_date,
        "action_type": action.action_type.value,
        "share_multiplier": action.share_multiplier,
        "cash_per_share": action.cash_per_share,
        "verified": action.verified,
        "source": action.source,
        "reference": action.reference,
    }


def _fingerprints_by_date(
    group_code: str,
    dates: list[str],
    rows_by_date: dict[str, dict[str, DailyObservation]],
    constituents: tuple[Constituent, ...],
    actions: tuple[CorporateAction, ...],
) -> dict[str, str]:
    """Build prefix hashes so appending future sessions does not invalidate old checkpoints."""
    previous = hashlib.sha256(
        json.dumps({"group": group_code, "schema": 1}, sort_keys=True).encode("utf-8")
    ).hexdigest()
    actions_by_date: dict[str, list[dict]] = {}
    for action in actions:
        actions_by_date.setdefault(action.effective_date, []).append(_action_payload(action))
    result = {}
    for day in dates:
        rows = [
            {
                "instrument_id": row.instrument_id, "date": row.date,
                "close": row.close, "shares": row.shares,
                "eligible": row.eligible, "stale": row.stale,
                "carried_forward": row.carried_forward,
                "source_gap_verified": row.source_gap_verified,
            }
            for _, row in sorted(rows_by_date[day].items())
        ]
        active = (
            list(constituents_on_date(constituents, day, group_code))
            if constituents else sorted(
                key for key, row in rows_by_date[day].items() if row.eligible
            )
        )
        payload = {
            "date": day,
            "observations": rows,
            "active_constituents": active,
            "actions": sorted(
                actions_by_date.get(day, []),
                key=lambda item: (item["instrument_id"], item["action_type"], item["reference"] or ""),
            ),
        }
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        previous = hashlib.sha256(previous.encode("ascii") + encoded).hexdigest()
        result[day] = previous
    return result


def _definitions(group_code: str, series_codes: tuple[str, ...] | None = None) -> dict[str, IndexDefinition]:
    enabled = series_codes or tuple(SERIES_SPECS)
    return {
        code: IndexDefinition(
            code, group_code, weighting, method, 1000.0, "monthly", "total_shares", "UNVERIFIED"
        )
        for code, (weighting, method) in SERIES_SPECS.items() if code in enabled
    }


def _persist_day(
    connection: sqlite3.Connection,
    index_repository: IndexRepository,
    constituent_repository: ConstituentRepository,
    checkpoint_repository: BackfillCheckpointRepository,
    group_code: str,
    day: str,
    definitions: dict[str, IndexDefinition],
    points: dict[str, object],
    states: dict[str, dict],
    fingerprint: str,
    algorithm_version: str,
) -> None:
    if connection.in_transaction:
        raise BackfillStateError("daily persistence requires no active transaction")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for code, definition in definitions.items():
            series = IndexSeries(definition, (points[code],))
            index_repository._write_series(series)
            constituent_repository._write_series_weights(series, replace=False)
            checkpoint_repository.save_checkpoint(
                group_code, code, day, algorithm_version, fingerprint, states[code]
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def _prepare_resume(
    group_code: str,
    dates: list[str],
    fingerprints: dict[str, str],
    checkpoint_repository: BackfillCheckpointRepository,
    algorithm_version: str,
    rebuild_from_date: str | None,
    codes: tuple[str, ...],
) -> tuple[str | None, dict[str, dict] | None]:
    latest = {code: checkpoint_repository.latest(group_code, code) for code in codes}
    present = [item for item in latest.values() if item is not None]
    if present and len(present) != len(codes):
        if rebuild_from_date is not None and dates and date.fromisoformat(rebuild_from_date) <= date.fromisoformat(dates[0]):
            return None, None
        raise BackfillStateError(
            "partial enabled-series checkpoint set detected; pass rebuild_from_date "
            "at or before the first available session for a full-origin rebuild"
        )
    if not present:
        if rebuild_from_date is not None:
            date.fromisoformat(rebuild_from_date)
        return None, None

    dates_by_series = {item["checkpoint_date"] for item in present}
    if len(dates_by_series) != 1:
        raise BackfillStateError("four index series have different checkpoint dates")
    latest_date = next(iter(dates_by_series))
    if latest_date not in fingerprints:
        raise BackfillStateError("checkpoint date is absent from current source history")

    if rebuild_from_date is None:
        for code, item in latest.items():
            if item["algorithm_version"] != algorithm_version:
                raise BackfillStateError(
                    "algorithm version changed; pass rebuild_from_date to rebuild the affected history"
                )
            if item["input_fingerprint"] != fingerprints[latest_date]:
                raise BackfillStateError(
                    "historical inputs changed before the checkpoint; pass rebuild_from_date "
                    "at or before the first corrected session"
                )
        return latest_date, {code: latest[code]["state"] for code in codes}

    date.fromisoformat(rebuild_from_date)
    prior = {
        code: checkpoint_repository.before(group_code, code, rebuild_from_date)
        for code in codes
    }
    prior_items = [item for item in prior.values() if item is not None]
    if prior_items and len(prior_items) != len(codes):
        if dates and date.fromisoformat(rebuild_from_date) <= date.fromisoformat(dates[0]):
            return None, None
        raise BackfillStateError("partial pre-rebuild enabled-series checkpoint set detected")
    if not prior_items:
        return None, None
    prior_dates = {item["checkpoint_date"] for item in prior_items}
    if len(prior_dates) != 1:
        raise BackfillStateError("four pre-rebuild checkpoints have different dates")
    prior_date = next(iter(prior_dates))
    if prior_date not in fingerprints:
        raise BackfillStateError("pre-rebuild checkpoint date is absent from current source history")
    for code, item in prior.items():
        if item["algorithm_version"] != algorithm_version:
            raise BackfillStateError(
                "algorithm changes require rebuilding from the first available session"
            )
        if item["input_fingerprint"] != fingerprints[prior_date]:
            raise BackfillStateError(
                "rebuild_from_date is too late: source corrections also affect the preserved prefix"
            )
    return prior_date, {code: prior[code]["state"] for code in codes}


def run_historical_backfill(
    group_codes: Iterable[str],
    load_observations: Callable[[str], Iterable[DailyObservation]],
    load_constituents: Callable[[str], Iterable[Constituent]],
    load_actions: Callable[[str], Iterable[CorporateAction]],
    repository: IndexRepository,
    *,
    constituent_repository: ConstituentRepository | None = None,
    checkpoint_repository: BackfillCheckpointRepository | None = None,
    rebuild_from_date: str | None = None,
    algorithm_version: str = "sector-index-phase3-v4",
    historical_membership_ready: bool = False,
    total_return_ready: bool = False,
    allow_provisional_current_membership: bool = False,
) -> dict[str, dict[str, IndexSeries]]:
    """Calculate all four sector series one trading day at a time with durable resume.

    New sessions append without recalculating prior sessions. A changed historical
    prefix is rejected unless the caller supplies an explicit rebuild_from_date.
    Each day's four index points, four weight snapshots and four checkpoints commit
    in one SQLite transaction.
    """
    if not algorithm_version.strip():
        raise ValueError("algorithm_version is required")
    if not historical_membership_ready and not allow_provisional_current_membership:
        raise BackfillStateError(
            "historical effective-dated group membership is not certified; "
            "set allow_provisional_current_membership=True only for an explicitly provisional run"
        )
    series_codes = tuple(SERIES_SPECS) if total_return_ready else (
        "sector_cap_price", "sector_equal_price",
    )
    connection = repository.connection
    if constituent_repository is None:
        constituent_repository = ConstituentRepository(connection)
        constituent_repository.initialize()
    if constituent_repository.connection is not connection:
        raise ValueError("index and constituent repositories must share the same SQLite connection")
    if checkpoint_repository is None:
        checkpoint_repository = BackfillCheckpointRepository(connection)
    checkpoint_repository.initialize()

    output: dict[str, dict[str, IndexSeries]] = {}
    for group_code in sorted(set(str(code) for code in group_codes)):
        observations = tuple(load_observations(group_code))
        members = tuple(load_constituents(group_code))
        actions = tuple(load_actions(group_code))
        rows_by_date: dict[str, dict[str, DailyObservation]] = {}
        for row in observations:
            date.fromisoformat(row.date)
            if row.instrument_id in rows_by_date.setdefault(row.date, {}):
                raise ValueError(f"duplicate observation {row.instrument_id}/{row.date}")
            rows_by_date[row.date][row.instrument_id] = row
        dates = sorted(rows_by_date)
        if not dates:
            raise ValueError(f"group {group_code} has no market observations")

        source_fingerprints = _fingerprints_by_date(group_code, dates, rows_by_date, members, actions)
        gate_payload = {
            "enabled_series": series_codes,
            "historical_membership_ready": bool(historical_membership_ready),
            "total_return_ready": bool(total_return_ready),
        }
        fingerprints = {
            day: hashlib.sha256(
                json.dumps(
                    {"source_fingerprint": source_fingerprints[day], "readiness_gate": gate_payload},
                    sort_keys=True, separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            for day in dates
        }
        has_checkpoints = any(
            checkpoint_repository.latest(group_code, code) is not None
            for code in series_codes
        )
        existing_points = any(
            connection.execute(
                "SELECT 1 FROM sector_index_points WHERE index_code=? LIMIT 1",
                (f"sector:{group_code}:{code}",),
            ).fetchone()
            for code in series_codes
        )
        if existing_points and not has_checkpoints and rebuild_from_date is None:
            raise BackfillStateError(
                "stored index points exist without Phase 3 checkpoints; pass rebuild_from_date "
                "to perform an explicit full rebuild"
            )
        if existing_points and not has_checkpoints and rebuild_from_date is not None:
            if connection.in_transaction:
                raise BackfillStateError("cannot rebuild legacy output inside an active transaction")
            connection.execute("BEGIN IMMEDIATE")
            try:
                for code in series_codes:
                    storage_code = f"sector:{group_code}:{code}"
                    connection.execute("DELETE FROM sector_index_points WHERE index_code=?", (storage_code,))
                    connection.execute("DELETE FROM sector_index_constituent_weights WHERE index_id=?", (storage_code,))
                checkpoint_repository.delete_checkpoints_from(group_code, "0001-01-01")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        resume_date, states = _prepare_resume(
            group_code, dates, fingerprints, checkpoint_repository,
            algorithm_version, rebuild_from_date, series_codes,
        )
        if rebuild_from_date is not None:
            rebuild_date = next((day for day in dates if day >= rebuild_from_date), None)
            if rebuild_date is None:
                raise ValueError("rebuild_from_date is later than the latest available observation")
            if connection.in_transaction:
                raise BackfillStateError("cannot begin controlled rebuild inside an active transaction")
            connection.execute("BEGIN IMMEDIATE")
            try:
                for code in series_codes:
                    storage_code = f"sector:{group_code}:{code}"
                    connection.execute(
                        "DELETE FROM sector_index_points WHERE index_code=? AND date>=?",
                        (storage_code, rebuild_date),
                    )
                    connection.execute(
                        "DELETE FROM sector_index_constituent_weights WHERE index_id=? AND date>=?",
                        (storage_code, rebuild_date),
                    )
                checkpoint_repository.delete_checkpoints_from(group_code, rebuild_date)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            # A checkpoint strictly before the rebuild boundary is retained.
            resume_date = resume_date if resume_date and resume_date < rebuild_date else None
            if resume_date is None:
                states = None

        definitions = _definitions(group_code, series_codes)
        start_index = dates.index(resume_date) + 1 if resume_date else 0
        if resume_date is not None and states is None:
            raise BackfillStateError("resume state is missing")

        for day in dates[start_index:]:
            points: dict[str, object] = {}
            next_states: dict[str, dict] = {}
            try:
                if states is None:
                    for code, definition in definitions.items():
                        point, state = initialize_index_state(
                            definition, day, rows_by_date[day], members
                        )
                        points[code], next_states[code] = point, state
                else:
                    for code, definition in definitions.items():
                        point, state = calculate_next_index_point(
                            definition, states[code], day, rows_by_date[day], members, actions
                        )
                        points[code], next_states[code] = point, state
                readiness_reasons = []
                if not historical_membership_ready:
                    readiness_reasons.append("historical membership is not verified; current-snapshot membership is used")
                if not total_return_ready:
                    readiness_reasons.append("complete verified cash-dividend history is not certified; Total Return is blocked")
                readiness_reasons.extend([
                    "production source database identity and live data audit are pending",
                    "price units and currency are not independently verified",
                ])
                membership_basis = "verified_effective_dated_history" if historical_membership_ready else "current_snapshot_only"
                points = {
                    code: replace(point, metadata={
                        **dict(getattr(point, "metadata", {}) or {}),
                        "readiness_status": "provisional",
                        "readiness_reasons": readiness_reasons,
                        "membership_basis": membership_basis,
                        "total_return_history_certified": bool(total_return_ready),
                    })
                    for code, point in points.items()
                }
                _persist_day(
                    connection, repository, constituent_repository, checkpoint_repository,
                    group_code, day, definitions, points, next_states,
                    fingerprints[day], algorithm_version,
                )
                states = next_states
            except Exception as exc:
                message = str(exc)
                symbols = sorted(set(re.findall(r"'([^']+)'", message)))
                if not symbols:
                    match = re.search(r"for ([A-Za-z0-9._-]+) on ", message)
                    if match:
                        symbols = [match.group(1)]
                for instrument_id in symbols or [None]:
                    checkpoint_repository.record_error(
                        group_code, day, type(exc).__name__, message,
                        fingerprints[day], instrument_id=instrument_id,
                    )
                raise

        if not total_return_ready:
            with connection:
                for code in ("sector_cap_total_return", "sector_equal_total_return"):
                    connection.execute(
                        "UPDATE sector_indices SET status='blocked', updated_at=CURRENT_TIMESTAMP WHERE index_id=?",
                        (f"sector:{group_code}:{code}",),
                    )
        output[group_code] = {
            code: repository.load_series(code, group_code=group_code)
            for code in series_codes
        }
    return output
