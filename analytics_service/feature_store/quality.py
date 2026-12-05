"""Separate source-quality metadata; never collapse quality into availability."""
from __future__ import annotations


QUALITY_STATES = frozenset({"valid", "partial", "ambiguous", "invalid", "unknown"})


def quality(*, status: str, eligible: int | None, excluded: int | None,
            missing_sources: int = 0, notes: tuple[str, ...] = ()) -> dict:
    if status not in QUALITY_STATES:
        raise ValueError("invalid_feature_quality_status")
    for value in (eligible, excluded, missing_sources):
        if value is not None and (isinstance(value, bool) or value < 0):
            raise ValueError("invalid_quality_count")
    denominator = None if eligible is None or excluded is None else eligible + excluded
    ratio = None if not denominator else eligible / denominator
    return {
        "status": status,
        "eligible_observation_count": eligible,
        "excluded_observation_count": excluded,
        "missing_source_count": missing_sources,
        "coverage_ratio": ratio,
        "coverage_denominator": denominator,
        "notes": list(notes),
    }
