"""Stable Phase 6 feature contract types."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any


ENTITY_SCOPES = frozenset({"session", "user", "feature", "target", "page", "tab", "panel"})
DATA_TYPES = frozenset({"integer", "number", "boolean", "string", "timestamp", "object"})


@dataclass(frozen=True)
class FeatureDefinition:
    feature_key: str
    feature_group: str
    entity_scope: str
    data_type: str
    description: str
    calculation_definition: str
    source_requirements: tuple[str, ...]
    time_window: str
    aggregation_method: str
    nullable: bool
    availability_policy: str
    algorithm_version: str
    definition_version: int
    privacy_classification: str
    introduced_at: str
    deprecated_at: str | None = None

    def validate(self) -> None:
        import re
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", self.feature_key):
            raise ValueError("invalid_feature_key")
        if self.entity_scope not in ENTITY_SCOPES or self.data_type not in DATA_TYPES:
            raise ValueError("invalid_feature_scope_or_type")
        if self.definition_version < 1 or not self.algorithm_version:
            raise ValueError("invalid_feature_version")
        if not isinstance(self.nullable, bool):
            raise ValueError("invalid_feature_nullability")
        try:
            introduced = date.fromisoformat(self.introduced_at)
            deprecated = date.fromisoformat(self.deprecated_at) if self.deprecated_at else None
        except (TypeError, ValueError):
            raise ValueError("invalid_feature_lifecycle_date") from None
        if deprecated is not None and deprecated < introduced:
            raise ValueError("invalid_feature_lifecycle_order")
        if not self.source_requirements or not self.calculation_definition:
            raise ValueError("incomplete_feature_definition")


@dataclass(frozen=True)
class FeatureValue:
    entity_scope: str
    entity_id: str
    feature_key: str
    definition_version: int
    algorithm_version: str
    value: Any
    value_type: str
    observation_window_start: datetime | None
    observation_window_end: datetime | None
    computed_at: datetime
    source_generations: dict[str, int]
    availability_status: str
    quality: dict
    reason_code: str | None = None
    published_at: datetime | None = None
