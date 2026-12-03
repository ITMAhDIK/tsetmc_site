"""Deterministic full-range refresh until incremental state is designed in Phase 2.

A single daily snapshot cannot reconstruct previous weights or divisor history.
This job therefore recomputes from the declared common base date and idempotently
upserts the service-owned output. Production scheduling is not enabled here.
"""
from .historical_backfill import run_historical_backfill


def run_daily_calculation(
    repository, group_code, observations, constituents, actions=(), *,
    base_date=None, base_value=1000.0, coverage=None, rebalance_frequency="monthly",
):
    return run_historical_backfill(
        repository, group_code, observations, constituents, actions,
        base_date=base_date, base_value=base_value, coverage=coverage,
        rebalance_frequency=rebalance_frequency,
    )
