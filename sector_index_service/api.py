from __future__ import annotations
from dataclasses import asdict
from typing import Iterable
from .engine.index_calculator import DailyObservation, calculate_index, build_four_indices
from .models.index import IndexDefinition, IndexSeries, WeightingMethod, ReturnMethod
from .models.constituent import Constituent
from .models.corporate_action import CorporateAction

def calculate_sector_indices(group_code: str, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = ()) -> dict[str, IndexSeries]:
    return build_four_indices(group_code, observations, constituents, actions)

def calculate_sector_price_indices(group_code: str, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = ()) -> dict[str, IndexSeries]:
    """Calculate only price-return series when dividend completeness is not certified."""
    rows, members, events = tuple(observations), tuple(constituents), tuple(actions)
    return {
        "sector_cap_price": calculate_index(
            IndexDefinition("sector_cap_price", group_code, WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
            rows, members, events,
        ),
        "sector_equal_price": calculate_index(
            IndexDefinition("sector_equal_price", group_code, WeightingMethod.EQUAL, ReturnMethod.PRICE),
            rows, members, events,
        ),
    }

def serialize_series(series: IndexSeries) -> dict[str, object]:
    return {"definition": asdict(series.definition), "points": [asdict(point) for point in series.points]}

__all__ = ["DailyObservation", "IndexDefinition", "Constituent", "CorporateAction", "calculate_index", "calculate_sector_indices", "calculate_sector_price_indices", "serialize_series"]
