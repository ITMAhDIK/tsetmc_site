from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Iterable, Mapping

from ..models.index import IndexPoint


_REQUIRED_METHODOLOGY_FIELDS = (
    "index_type", "weighting", "return_method", "base_date", "base_value",
    "membership_basis", "shares_basis", "adjustment_method",
    "rebalance_frequency", "currency",
)


@dataclass(frozen=True)
class OfficialIndexObservation:
    date: str
    value: float

    def __post_init__(self) -> None:
        date.fromisoformat(self.date)
        if not isfinite(float(self.value)) or self.value <= 0:
            raise ValueError("official index value must be finite and positive")


@dataclass(frozen=True)
class OfficialBenchmarkComparison:
    status: str
    reason: str | None
    common_dates: int
    max_absolute_level_difference: float | None = None
    mean_absolute_level_difference: float | None = None
    max_absolute_return_difference: float | None = None
    mean_absolute_return_difference: float | None = None
    first_common_date: str | None = None
    last_common_date: str | None = None


def _validate_methodology(methodology: Mapping[str, object], label: str) -> None:
    missing = [key for key in _REQUIRED_METHODOLOGY_FIELDS
               if key not in methodology or methodology[key] in (None, "")]
    if missing:
        raise ValueError(f"{label} methodology missing required fields: {', '.join(missing)}")
    if (not isinstance(methodology["base_value"], (int, float))
            or not isfinite(float(methodology["base_value"]))
            or float(methodology["base_value"]) <= 0):
        raise ValueError(f"{label} methodology base_value must be finite and positive")
    date.fromisoformat(str(methodology["base_date"]))


def compare_official_index(
    calculated_points: Iterable[IndexPoint],
    official_observations: Iterable[OfficialIndexObservation],
    calculated_methodology: Mapping[str, object],
    official_methodology: Mapping[str, object],
) -> OfficialBenchmarkComparison:
    """Compare only methodology-aligned series; discrepancies are diagnostics, not verdicts."""
    _validate_methodology(calculated_methodology, "calculated")
    _validate_methodology(official_methodology, "official")

    mismatches = []
    for field in _REQUIRED_METHODOLOGY_FIELDS:
        left, right = calculated_methodology[field], official_methodology[field]
        same = (abs(float(left) - float(right)) <= 1e-9
                if field == "base_value" else left == right)
        if not same:
            mismatches.append(field)
    if mismatches:
        return OfficialBenchmarkComparison(
            "incomparable", "methodology mismatch: " + ", ".join(mismatches), 0
        )

    calculated: dict[str, IndexPoint] = {}
    for point in calculated_points:
        date.fromisoformat(point.date)
        if point.date in calculated:
            raise ValueError(f"duplicate calculated index date: {point.date}")
        if not isfinite(float(point.value)) or point.value <= 0:
            raise ValueError(f"invalid calculated index value on {point.date}")
        calculated[point.date] = point

    official: dict[str, OfficialIndexObservation] = {}
    for row in official_observations:
        if row.date in official:
            raise ValueError(f"duplicate official index date: {row.date}")
        official[row.date] = row

    common = sorted(set(calculated) & set(official))
    if len(common) < 2:
        return OfficialBenchmarkComparison(
            "insufficient_overlap", "at least two common trading dates are required",
            len(common), first_common_date=common[0] if common else None,
            last_common_date=common[-1] if common else None,
        )

    level_diffs = [abs(calculated[d].value - official[d].value) for d in common]
    return_diffs = [
        abs((calculated[curr].value / calculated[prev].value - 1.0)
            - (official[curr].value / official[prev].value - 1.0))
        for prev, curr in zip(common, common[1:])
    ]
    return OfficialBenchmarkComparison(
        "comparable", None, len(common),
        max(level_diffs), sum(level_diffs) / len(level_diffs),
        max(return_diffs), sum(return_diffs) / len(return_diffs),
        common[0], common[-1],
    )
