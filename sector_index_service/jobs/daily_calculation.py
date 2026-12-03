from .historical_backfill import run_historical_backfill
def run_daily_calculation(repository,group_code,observations,constituents,actions=(),*,base_date=None,base_value=1000.0):
 """Idempotent refresh; unique (index_id,date) keys make safe reruns."""
 return run_historical_backfill(repository,group_code,observations,constituents,actions,base_date=base_date,base_value=base_value)
