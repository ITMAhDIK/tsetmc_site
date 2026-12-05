"""Bounded group-level orchestration with resumable, staged publication."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from hashlib import sha256
from itertools import chain
import json

from ..engine.index_calculator import calculate_price_indices, calculate_sector_indices
from ..models.index import IndexDefinition, IndexVariant
from ..analytics import build_member_daily_analytics
from .sqlite_writer import SQLiteWriter


def _now():
    return datetime.now(timezone.utc).isoformat()


def _definitions(group, series, base_value, base_date, frequency):
    variants = {key.rsplit(":", 1)[1] for key in series}
    return [IndexDefinition(f"{group}:{v.value}", group, v, base_value, base_date,
                             rebalance_frequency=frequency)
            for v in IndexVariant if v.value in variants]


def _run_one(writer, group, job, batch_size, resume, force_rebuild):
    observations = tuple(job["observations"])
    constituents = tuple(job["constituents"])
    actions = tuple(job.get("actions", ()))
    base_date = job.get("base_date")
    base_value = job.get("base_value", 1000.0)
    coverage = job.get("coverage")
    frequency = job.get("rebalance_frequency", "monthly")
    common = dict(base_date=base_date, base_value=base_value,
                  rebalance_frequency=frequency)
    if coverage is None:
        series = calculate_price_indices(group, observations, constituents, actions, **common)
    else:
        series = calculate_sector_indices(
            group, observations, constituents, actions, coverage=coverage, **common
        )
    fingerprint = next(iter(series.values()))[0].input_fingerprint
    auxiliary_inputs = {
        "instrument_metadata": job.get("instrument_metadata", ()),
        "weight_history": job.get("weight_history", ()),
        "data_quality": job.get("data_quality", ()),
        "sector_metadata": job.get("sector_metadata", ()),
        "membership_complete": bool(job.get("membership_complete", False)),
    }
    if any(auxiliary_inputs.values()):
        fingerprint = sha256((
            fingerprint + json.dumps(auxiliary_inputs, sort_keys=True, default=str,
                                     separators=(",", ":"))
        ).encode()).hexdigest()
    days = sorted({row.date for rows in series.values() for row in rows})
    if not days:
        raise ValueError(f"{group}: calculation produced no trading dates")
    run_id = sha256(f"{group}:{fingerprint}".encode()).hexdigest()[:32]
    if force_rebuild:
        run_id = sha256(f"{group}:{fingerprint}:rebuild".encode()).hexdigest()[:32]
    def calculated_weight_history():
        for index_id, rows in series.items():
            for position, row in enumerate(rows):
                if not row.weights:
                    continue
                next_date = rows[position + 1].date if position + 1 < len(rows) else None
                for ins_code, weight in row.weights.items():
                    yield {
                        "index_id": index_id, "ins_code": ins_code,
                        "valid_from": row.date, "valid_to": next_date,
                        "weight": weight, "weight_kind": "closing_portfolio_weight",
                        "source": f"sector-index-calculator/{row.algorithm_version}/{row.input_fingerprint}",
                    }
    weight_history = chain(job.get("weight_history", ()), calculated_weight_history())
    member_analytics = build_member_daily_analytics(
        group, observations, constituents, series, actions=actions,
        membership_provenance=job.get("membership_provenance", {}),
        tax_rate=coverage.tax_rate if coverage is not None else "0",
    )

    def calculated_data_quality():
        if not job.get("membership_complete", False):
            return
        for index_id, rows in series.items():
            for row in rows:
                expected = sum(
                    1 for constituent in constituents
                    if constituent.group_code == group and constituent.active_on(row.date)
                )
                if expected <= 0:
                    continue
                observed = int(row.constituent_count)
                if observed > expected:
                    raise ValueError(
                        f"{index_id} {row.date}: observed constituents exceed complete membership"
                    )
                missing = expected - observed
                yield {
                    "index_id": index_id, "date": row.date,
                    "expected_constituents": expected,
                    "observed_constituents": observed,
                    "coverage_ratio": observed / expected,
                    "missing_observations": missing,
                    "quality_status": "complete" if missing == 0 else "incomplete",
                }

    supplied_quality = list(job.get("data_quality", ()))
    if supplied_quality:
        data_quality = supplied_quality
    elif job.get("membership_complete", False):
        data_quality = calculated_data_quality()
    else:
        data_quality = ()
    prepared = writer.submit("prepare_run", run_id, _now(), days[0], days[-1], fingerprint)
    if prepared["already_complete"]:
        return {"group_code": group, "run_id": run_id, "status": "already_complete",
                "dates": len(days), "rows": sum(map(len, series.values())), "series": series}
    try:
        cp = prepared["checkpoint"] if resume else None
        last_date = cp["last_completed_date"] if cp else None
        row_count = int(cp["rows_written"]) if cp else 0
        checksum = cp["checksum"] if cp else "0" * 64
        pending = []
        for day in days:
            if last_date and day <= last_date:
                continue
            pending.extend(row for values in series.values() for row in values if row.date == day)
            if len(pending) >= batch_size * len(series):
                pending.sort(key=lambda x: (x.date, x.index_id))
                payload = [[x.index_id, x.date, x.value, x.daily_return, x.input_fingerprint]
                           for x in pending]
                checksum = sha256((checksum + json.dumps(
                    payload, sort_keys=True, separators=(",", ":")
                )).encode()).hexdigest()
                row_count += len(pending)
                writer.submit("save_stage_batch_and_checkpoint", run_id, pending, day,
                              row_count, checksum, _now())
                last_date, pending = day, []
        if pending:
            pending.sort(key=lambda x: (x.date, x.index_id))
            final_date = pending[-1].date
            payload = [[x.index_id, x.date, x.value, x.daily_return, x.input_fingerprint]
                       for x in pending]
            checksum = sha256((checksum + json.dumps(
                payload, sort_keys=True, separators=(",", ":")
            )).encode()).hexdigest()
            row_count += len(pending)
            writer.submit("save_stage_batch_and_checkpoint", run_id, pending, final_date,
                          row_count, checksum, _now())
        definitions = _definitions(group, series, base_value, base_date, frequency)
        count = writer.submit("promote_run", run_id, definitions, _now(),
                              instrument_metadata=job.get("instrument_metadata", ()),
                              weight_history=weight_history,
                              data_quality=data_quality,
                              sector_metadata=job.get("sector_metadata", ()),
                              member_analytics=member_analytics)
        return {"group_code": group, "run_id": run_id, "status": "success",
                "dates": len(days), "rows": count, "fingerprint": fingerprint, "series": series}
    except Exception as exc:
        try:
            writer.submit("fail_run", run_id, _now(), f"{type(exc).__name__}: {exc}")
        except Exception:
            pass
        raise


def run_backfill_groups(repository, jobs, *, max_workers=4, batch_size=20,
                        writer_queue_size=8, resume=True, force_rebuild=False):
    """Run bounded parallel group calculations; serialize all service DB writes."""
    if max_workers < 1 or batch_size < 1:
        raise ValueError("max_workers and batch_size must be positive")
    if not jobs:
        return {}
    results, errors = {}, {}
    with SQLiteWriter(repository, queue_size=writer_queue_size) as writer:
        iterator = iter(jobs.items())
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="sector-index") as pool:
            pending = {}
            for _ in range(min(max_workers, len(jobs))):
                group, job = next(iterator)
                pending[pool.submit(_run_one, writer, group, job, batch_size,
                                    resume, force_rebuild)] = group
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    group = pending.pop(future)
                    try:
                        results[group] = future.result()
                    except Exception as exc:
                        errors[group] = f"{type(exc).__name__}: {exc}"
                    try:
                        next_group, next_job = next(iterator)
                    except StopIteration:
                        continue
                    pending[pool.submit(_run_one, writer, next_group, next_job,
                                        batch_size, resume, force_rebuild)] = next_group
    if errors:
        raise BackfillGroupError(results, errors)
    return results


class BackfillGroupError(RuntimeError):
    def __init__(self, completed, errors):
        self.completed, self.errors = completed, errors
        super().__init__(f"{len(errors)} sector-index group(s) failed: {errors}")
