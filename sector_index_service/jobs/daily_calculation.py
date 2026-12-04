from __future__ import annotations
from typing import Callable, Iterable
from ..api import calculate_sector_indices
from ..engine.index_calculator import DailyObservation
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from ..models.index import IndexSeries
from ..repositories.index_repository import IndexRepository

def run_daily_calculation(group_code: str, observations: Iterable[DailyObservation],
    constituents: Iterable[Constituent], actions: Iterable[CorporateAction],
    repository: IndexRepository) -> dict[str, IndexSeries]:
    """Calculate and upsert the supplied window; callers must include the prior close."""
    result = calculate_sector_indices(group_code, tuple(observations), tuple(constituents), tuple(actions))
    for series in result.values():
        repository.save_series(series)
    return result
