from __future__ import annotations
from typing import Callable, Iterable
from ..api import calculate_sector_indices
from ..engine.index_calculator import DailyObservation
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from ..models.index import IndexSeries
from ..repositories.index_repository import IndexRepository

def run_historical_backfill(group_codes: Iterable[str], load_observations: Callable[[str], Iterable[DailyObservation]],
    load_constituents: Callable[[str], Iterable[Constituent]], load_actions: Callable[[str], Iterable[CorporateAction]],
    repository: IndexRepository) -> dict[str, dict[str, IndexSeries]]:
    """Rebuild each requested group deterministically; persistence is idempotent by (index,date)."""
    result = {}
    for group_code in sorted(set(group_codes)):
        series = calculate_sector_indices(group_code, tuple(load_observations(group_code)),
            tuple(load_constituents(group_code)), tuple(load_actions(group_code)))
        for item in series.values():
            repository.replace_series(item)
        result[group_code] = series
    return result
