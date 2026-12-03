from datetime import datetime, timezone
from uuid import uuid4

from ..engine.index_calculator import calculate_sector_indices
from ..models.index import IndexDefinition, IndexVariant


def run_historical_backfill(
    repository, group_code, observations, constituents, actions=(), *,
    base_date=None, base_value=1000.0, coverage=None, rebalance_frequency="monthly",
):
    observations = tuple(observations)
    series = calculate_sector_indices(
        group_code, observations, constituents, actions,
        base_date=base_date, base_value=base_value, coverage=coverage,
        rebalance_frequency=rebalance_frequency,
    )
    run_id = uuid4().hex
    now = datetime.now(timezone.utc).isoformat()
    days = sorted({item.date for item in observations})
    fingerprint = next(iter(series.values()))[0].input_fingerprint
    repository.start_run(run_id, now, days[0] if days else None, days[-1] if days else None, fingerprint)
    try:
        definitions = [
            IndexDefinition(
                f"{group_code}:{variant.value}", group_code, variant,
                base_value, base_date, rebalance_frequency=rebalance_frequency,
            )
            for variant in IndexVariant
        ]
        all_values = [
            item for variant in IndexVariant
            for item in series[f"{group_code}:{variant.value}"]
        ]
        repository.save_calculation_batch(definitions, all_values)
        repository.finish_run(run_id, datetime.now(timezone.utc).isoformat(), "success")
        return {"run_id": run_id, "status": "success", "series": series}
    except Exception as exc:
        repository.finish_run(run_id, datetime.now(timezone.utc).isoformat(), "failed", str(exc)[:1000])
        raise
