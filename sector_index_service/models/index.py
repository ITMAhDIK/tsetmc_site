from dataclasses import dataclass
from datetime import date
from enum import Enum


class IndexVariant(str, Enum):
    SECTOR_CAP_PRICE = "sector_cap_price"
    SECTOR_EQUAL_PRICE = "sector_equal_price"
    SECTOR_CAP_TOTAL_RETURN = "sector_cap_total_return"
    SECTOR_EQUAL_TOTAL_RETURN = "sector_equal_total_return"


@dataclass(frozen=True)
class IndexDefinition:
    index_id: str
    group_code: str
    variant: IndexVariant
    base_value: float = 1000.0
    base_date: str | None = None
    rebalance_frequency: str = "monthly"
    methodology_version: str = "1.2"

    def __post_init__(self):
        if not self.index_id.strip() or not self.group_code.strip():
            raise ValueError("index_id and group_code are required")
        if self.base_value <= 0:
            raise ValueError("base_value must be positive")
        if not isinstance(self.variant, IndexVariant):
            raise ValueError("unsupported index variant")
        if self.base_date:
            try:
                date.fromisoformat(self.base_date)
            except ValueError:
                raise ValueError("base_date must be Gregorian YYYY-MM-DD") from None
        if self.rebalance_frequency not in {"monthly", "quarterly"}:
            raise ValueError("rebalance_frequency must be monthly or quarterly")
        if not self.methodology_version.strip():
            raise ValueError("methodology_version is required")


@dataclass(frozen=True)
class IndexValue:
    index_id: str
    date: str
    value: float
    daily_return: float | None
    divisor: float | None
    aggregate_market_value: float | None
    constituent_count: int
    quality_status: str = "valid"
    cumulative_return: float | None = None
    input_fingerprint: str = ""
    algorithm_version: str = "1.2"
    weights: dict[str, float] | None = None

    def __post_init__(self):
        try:
            date.fromisoformat(self.date)
        except ValueError:
            raise ValueError("date must be Gregorian YYYY-MM-DD") from None
        numeric = [self.value]
        numeric.extend(
            value for value in (
                self.daily_return, self.divisor,
                self.aggregate_market_value, self.cumulative_return,
            ) if value is not None
        )
        if any(not __import__("math").isfinite(float(value)) for value in numeric):
            raise ValueError("index output values must be finite")
        if self.value <= 0 or self.constituent_count <= 0:
            raise ValueError("index value and constituent_count must be positive")
        if self.divisor is not None and self.divisor <= 0:
            raise ValueError("divisor must be positive")
        if self.quality_status != "valid":
            raise ValueError("only validated rows may be represented as IndexValue")
        if self.weights is not None:
            values = [float(weight) for weight in self.weights.values()]
            if any(not __import__("math").isfinite(weight) or weight < 0 or weight > 1 for weight in values):
                raise ValueError("historical constituent weights must be finite and in [0,1]")
            if values and abs(sum(values) - 1.0) > 1e-8:
                raise ValueError("historical constituent weights must sum to one")
