from __future__ import annotations
from typing import Iterable
from ..api import calculate_sector_indices
from ..engine.index_calculator import DailyObservation
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from ..models.index import IndexSeries
from ..repositories.index_repository import IndexRepository

def run_daily_calculation(group_code: str, observations: Iterable[DailyObservation],
    constituents: Iterable[Constituent], actions: Iterable[CorporateAction],
    repository: IndexRepository) -> dict[str, IndexSeries]:
    """Recalculate from the common base date through the latest session.

    The engine is path-based and does not persist portfolio weights/state sufficient
    for a one-day incremental update. Therefore callers must supply the complete
    history from the common base date; the result atomically replaces the stored
    series so the base is never accidentally reset to 1000 on each daily run.
    """
    result = calculate_sector_indices(group_code, tuple(observations), tuple(constituents), tuple(actions))
    for series in result.values():
        repository.replace_series(series)
    return result
