"""Canonical availability semantics for derived behavioral features."""
from __future__ import annotations

AVAILABILITY_STATES = frozenset({
    "available", "unavailable", "insufficient_data", "incomplete_observation",
    "ambiguous_source", "stale", "suppressed", "invalid",
})


def availability(state: str, reason_code: str | None = None) -> dict:
    if state not in AVAILABILITY_STATES:
        raise ValueError("invalid_feature_availability")
    if state == "available" and reason_code is not None:
        raise ValueError("available_feature_cannot_have_unavailability_reason")
    if state != "available" and not reason_code:
        raise ValueError("unavailable_feature_requires_reason_code")
    return {"availability_status": state, "reason_code": reason_code}
