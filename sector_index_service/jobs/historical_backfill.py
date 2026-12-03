"""Resumable historical backfill entry points."""
from .worker import run_backfill_groups


def run_historical_backfill(
    repository, group_code, observations, constituents, actions=(), *,
    base_date=None, base_value=1000.0, coverage=None, rebalance_frequency="monthly",
    batch_size=20, resume=True, force_rebuild=False,
):
    result = run_backfill_groups(repository, {group_code: {
        "observations": observations, "constituents": constituents, "actions": actions,
        "base_date": base_date, "base_value": base_value, "coverage": coverage,
        "rebalance_frequency": rebalance_frequency,
    }}, max_workers=1, batch_size=batch_size, resume=resume,
       force_rebuild=force_rebuild)
    return result[group_code]
