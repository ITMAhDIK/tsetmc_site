"""Bounded group-level orchestration with resumable, staged publication."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from hashlib import sha256
import json

from ..engine.index_calculator import calculate_price_indices, calculate_sector_indices
from ..models.index import IndexDefinition, IndexVariant
from .sqlite_writer import SQLiteWriter


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _definitions(group_code, series, base_value, base_date, rebalance_frequency):
    variants = {key.rsplit(":", 1)[1] for key in series}
    return [
        IndexDefinition(
            f"{group_code}:{variant.value}", group_code, variant, base_value,
            base_date, rebalance_frequency=rebalance_frequency,
        )
        for variant in IndexVariant if variant.value in variants
    ]


def _run_one(writer, group_code, job, *, batch_size, resume, force_rebuild):
    observations = tuple(job["observations"])
    constituents = tuple(job["constituents"])
    actions = tuple(job.get("actions", ()))
    base_date = job.get("base_date")
    base_value = job.get("base_value", 1000.0)
    coverage = job.get("coverage")
    rebalance = job.get("rebalance_frequency", "monthly")

    if coverage is None:
        series = calculate_price_indices(
            group_code, observations, constituents, actions,
            base_date=base_date, base_value=base_value,
            rebalance_frequency=rebalance,
        )
    else:
        series = calculate_sector_indices(
            group_code, observations, constituents, actions,
            base_date=base_date, base_value=base_value, coverage=coverage,
            rebalance_frequency=rebalance,
        )
    first_series = next(iter(series.values()))
    fingerprint = first_series[0].input_fingerprint
    days = sorted({row.date for values in series.values() for row in values})
    if not days:
        raise ValueError(f"{group_code}: calculation produced no trading dates")
    run_id = sha256(f"{group_code}:{fingerprint}".encode()).hexdigest()[:32]
    if force_rebuild:
        run_id = sha256(f"{group_code}:{fingerprint}:rebuild".encode()).hexdigest()[:32]

    prepared = writer.submit(
        "prepare_run", run_id, _utc_now(), days[0], days[-1], fingerprint
    )
    if prepared["already_complete"]:
        return {"group_code": group_code, "run_id": run_id, "status": "already_complete",
                "dates": len(days), "rows": sum(map(len, series.values())), "series": series}

    checkpoint = prepared["checkpoint"] if resume else None
    last_date = checkpoint["last_completed_date"] if checkpoint else None
    rows_written = int(checkpoint["rows_written"]) if checkpoint else 0
    checksum = checkpoint["checksum"] if checkpoint else "0" * 64
    pending = []
    for day in days:
        if last_date and day <= last_date:
            continue
        day_rows = [
            row for variant_rows in series.values()
            for row in variant_rows if row.date == day
        ]
        pending.extend(day_rows)
        if len(pending) >= batch_size * max(1, len(series)):
            pending.sort(key=lambda row: (row.date, row.index_id))
            encoded = json.dumps(
                [[r.index_id, r.date, r.value, r.daily_return, r.input_fingerprint]
                 for r in pending],
                sort_keys=True, separators=(",", ":"),
            )
            checksum = sha256((checksum + encoded).encode()).hexdigest()
            rows_written += len(pending)
            writer.submit(
                "save_stage_batch_and_checkpoint", run_id, pending, day,
                rows_written, checksum, _utc_now(),
            )
            last_date = day
            pending = []
    if pending:
        pending.sort(key=lambda row: (row.date, row.index_id))
        final_date = pending[-1].date
        encoded = json.dumps(
            [[r.index_id, r.date, r.value, r.daily_return, r.input_fingerprint]
             for r in pending],
            sort_keys=True, separators=(",", ":"),
        )
        checksum = sha256((checksum + encoded).encode()).hexdigest()
        rows_written += len(pending)
        writer.submit(
            "save_stage_batch_and_checkpoint", run_id, pending, final_date,
            rows_written, checksum, _utc_now(),
        )

    definitions = _definitions(group_code, series, base_value, base_date, rebalance)
    staged = writer.submit("promote_run", run_id, definitions, _utc_now())
    return {"group_code": group_code, "run_id": run_id, "status": "success",
            "dates": len(days), "rows": staged, "fingerprint": fingerprint, "series": series}


def run_backfill_groups(
    repository, jobs, *, max_workers=4, batch_size=20, writer_queue_size=8,
    resume=True, force_rebuild=False,
):
    """Run several group jobs concurrently; all SQLite writes go through one writer.

    jobs maps group_code to {observations, constituents, actions?, coverage?, ...}.
    Total-return variants are emitted only when validated coverage is supplied.
    """
    if max_workers < 1 or batch_size < 1:
        raise ValueError("max_workers and batch_size must be positive")
    if not jobs:
        return {}
    results = {}
    errors = {}
    with SQLiteWriter(repository, queue_size=writer_queue_size) as writer:
        iterator = iter(jobs.items())
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="sector-index") as pool:
            pending = {}
            for _ in range(min(max_workers, len(jobs))):
                group, job = next(iterator)
                pending[pool.submit(
                    _run_one, writer, group, job, batch_size=batch_size,
                    resume=resume, force_rebuild=force_rebuild,
                )] = group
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
                    pending[pool.submit(
                        _run_one, writer, next_group, next_job, batch_size=batch_size,
                        resume=resume, force_rebuild=force_rebuild,
                    )] = next_group
    if errors:
        raise BackfillGroupError(results, errors)
    return results


class BackfillGroupError(RuntimeError):
    def __init__(self, completed, errors):
        self.completed = completed
        self.errors = errors
        super().__init__(f"{len(errors)} sector-index group(s) failed: {errors}")
