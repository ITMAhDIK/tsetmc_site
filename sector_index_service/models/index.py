from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping

class WeightingMethod(str, Enum):
    CAPITALIZATION = "capitalization"
    EQUAL = "equal"

class ReturnMethod(str, Enum):
    PRICE = "price"
    TOTAL_RETURN = "total_return"

@dataclass(frozen=True)
class IndexDefinition:
    code: str
    group_code: str
    weighting: WeightingMethod
    return_method: ReturnMethod
    base_value: float = 1000.0
    rebalance_frequency: str = "monthly"
    shares_basis: str = "total_shares"
    currency: str = "UNVERIFIED"

    def __post_init__(self) -> None:
        if not self.code or not self.group_code:
            raise ValueError("index code and group_code are required")
        if self.base_value <= 0:
            raise ValueError("base_value must be positive")
        if self.rebalance_frequency not in {"monthly", "quarterly"}:
            raise ValueError("rebalance_frequency must be monthly or quarterly")
        if self.shares_basis not in {"total_shares", "free_float"}:
            raise ValueError("shares_basis must be total_shares or free_float")

@dataclass(frozen=True)
class IndexPoint:
    date: str
    value: float
    daily_return: float | None
    divisor: float | None = None
    constituent_count: int = 0
    metadata: Mapping[str, object] = field(default_factory=dict)

@dataclass(frozen=True)
class IndexSeries:
    definition: IndexDefinition
    points: tuple[IndexPoint, ...]

    @property
    def latest(self) -> IndexPoint | None:
        return self.points[-1] if self.points else None
