from __future__ import annotations
from dataclasses import asdict
from typing import Iterable
from .engine.index_calculator import DailyObservation, calculate_index, build_four_indices
from .models.index import IndexDefinition, IndexSeries
from .models.constituent import Constituent
from .models.corporate_action import CorporateAction

def calculate_sector_indices(group_code: str, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = ()) -> dict[str, IndexSeries]:
    return build_four_indices(group_code, observations, constituents, actions)

def serialize_series(series: IndexSeries) -> dict[str, object]:
    return {"definition": asdict(series.definition), "points": [asdict(point) for point in series.points]}

__all__ = ["DailyObservation", "IndexDefinition", "Constituent", "CorporateAction", "calculate_index", "calculate_sector_indices", "serialize_series"]
