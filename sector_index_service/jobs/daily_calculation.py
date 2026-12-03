"""Correctness-first daily publication for path-dependent sector index series."""
from .worker import run_backfill_groups


def run_incremental_calculation(repository, jobs, **kwargs):
    """Refresh groups from complete historical snapshots; never append isolated days."""
    return run_backfill_groups(repository, jobs, resume=True, **kwargs)


def run_daily_calculation(
    repository, group_code, observations=None, constituents=None, actions=(), *,
    base_date=None, base_value=1000.0, coverage=None, rebalance_frequency="monthly",
    batch_size=20, max_workers=1, writer_queue_size=8,
):
    """Backward-compatible single-group daily refresh; mapping input runs many groups."""
    if isinstance(group_code, dict):
        jobs = group_code
    else:
        if observations is None or constituents is None:
            raise ValueError("observations and constituents are required")
        jobs = {group_code: {
            "observations": observations, "constituents": constituents, "actions": actions,
            "base_date": base_date, "base_value": base_value, "coverage": coverage,
            "rebalance_frequency": rebalance_frequency,
        }}
    results = run_backfill_groups(repository, jobs, max_workers=max_workers,
                                  batch_size=batch_size, writer_queue_size=writer_queue_size,
                                  resume=True)
    return results if isinstance(group_code, dict) else results[group_code]
