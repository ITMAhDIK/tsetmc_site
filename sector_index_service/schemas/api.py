"""Typed request and response contracts for the public read API."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


IndexVariantName = Literal[
    "sector_cap_price", "sector_equal_price",
    "sector_cap_total_return", "sector_equal_total_return",
]


class ApiError(BaseModel):
    code: str
    message: str
    request_id: str
    details: dict = Field(default_factory=dict)


class HistoryQuery(BaseModel):
    index_type: IndexVariantName
    start_date: date | None = None
    end_date: date | None = None
    interval: Literal["daily", "weekly", "monthly"] = "daily"
    limit: int = Field(default=500, ge=1, le=5000)
    cursor: date | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        if self.start_date and self.end_date and (self.end_date - self.start_date).days > 365 * 10:
            raise ValueError("history range cannot exceed ten years")
        return self


class ComparisonQuery(BaseModel):
    sector_codes: list[str] = Field(min_length=2, max_length=20)
    index_type: IndexVariantName
    start_date: date
    end_date: date
    normalization: Literal["base_100", "percentage_return", "raw_index_value"] = "base_100"
    interval: Literal["daily", "weekly", "monthly"] = "daily"

    @field_validator("sector_codes")
    @classmethod
    def unique_codes(cls, value):
        cleaned = [item.strip() for item in value]
        if any(not item or len(item) > 32 for item in cleaned):
            raise ValueError("sector codes must be non-empty and at most 32 characters")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("sector_codes must be unique")
        return cleaned

    @model_validator(mode="after")
    def valid_range(self):
        if self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        if (self.end_date - self.start_date).days > 365 * 5:
            raise ValueError("comparison range cannot exceed five years")
        return self


class RankingQuery(BaseModel):
    index_type: IndexVariantName
    period: Literal["daily", "weekly", "monthly", "quarterly", "six_month", "yearly", "ytd"] = "monthly"
    sort_order: Literal["asc", "desc"] = "desc"
    minimum_completeness: float | None = Field(default=None, ge=0, le=100)
    limit: int = Field(default=100, ge=1, le=500)


class ConstituentQuery(BaseModel):
    date: date
    include_weights: bool = False
    limit: int = Field(default=500, ge=1, le=2000)
    offset: int = Field(default=0, ge=0, le=100000)
    include_unverified: bool = False
