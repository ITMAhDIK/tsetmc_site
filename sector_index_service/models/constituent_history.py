from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import ClassVar


@dataclass(frozen=True)
class IndexConstituent:
    index_id: str
    ins_code: str
    group_code: str
    valid_from: str
    valid_to: str | None = None
    initial_weight: float | None = None
    adjustment_factor: float = 1.0
    eligible: bool = True
    exclusion_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.index_id or not self.ins_code or not self.group_code:
            raise ValueError("index_id, ins_code and group_code are required")
        start = date.fromisoformat(self.valid_from)
        end = date.fromisoformat(self.valid_to) if self.valid_to else None
        if end is not None and end < start:
            raise ValueError("valid_to cannot precede valid_from")
        if self.initial_weight is not None and (not isfinite(self.initial_weight) or self.initial_weight < 0 or self.initial_weight > 1):
            raise ValueError("initial_weight must be between 0 and 1")
        if not isfinite(self.adjustment_factor) or self.adjustment_factor <= 0:
            raise ValueError("adjustment_factor must be finite and positive")
        if not self.eligible and not (self.exclusion_reason or "").strip():
            raise ValueError("ineligible constituent requires exclusion_reason")

    def active_on(self, day: str) -> bool:
        return self.eligible and self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)


@dataclass(frozen=True)
class IndexEvent:
    ins_code: str
    event_type: str
    effective_date: str
    index_id: str
    adjustment_factor: float = 1.0
    source_reference: str | None = None
    metadata: dict[str, object] | None = None

    ALLOWED_TYPES: ClassVar[frozenset[str]] = frozenset({
        "membership_added", "membership_removed", "group_changed",
        "capital_increase", "stock_split", "bonus_issue", "rights_issue", "share_count_change", "cash_dividend",
        "suspension", "resumption", "weight_rebalance", "price_adjustment",
    })

    def __post_init__(self) -> None:
        if not self.ins_code or not self.index_id:
            raise ValueError("ins_code and index_id are required")
        if self.event_type not in self.ALLOWED_TYPES:
            raise ValueError(f"unsupported index event type: {self.event_type}")
        date.fromisoformat(self.effective_date)
        if not isfinite(self.adjustment_factor) or self.adjustment_factor <= 0:
            raise ValueError("adjustment_factor must be finite and positive")
        corporate_types = {"capital_increase", "stock_split", "bonus_issue", "rights_issue",
                           "share_count_change", "price_adjustment", "cash_dividend"}
        if self.event_type in corporate_types | {"suspension", "resumption", "group_changed"}:
            if not (self.source_reference or "").strip():
                raise ValueError(f"{self.event_type} event requires a source_reference")
        if self.event_type in {"capital_increase", "stock_split", "bonus_issue", "rights_issue", "share_count_change"}:
            if self.adjustment_factor == 1:
                raise ValueError("share-changing events require an explicit non-unit adjustment_factor")
            metadata = self.metadata or {}
            if str(metadata.get("verified") or "").strip().lower() not in {"1", "true", "yes", "verified", "confirmed", "approved"}:
                raise ValueError("share-changing events must be verified")
            try:
                old_shares = float(metadata["old_shares"])
                new_shares = float(metadata["new_shares"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("share-changing events require old_shares and new_shares")
            if not isfinite(old_shares) or not isfinite(new_shares) or old_shares <= 0 or new_shares <= 0:
                raise ValueError("old_shares and new_shares must be finite and positive")
            if abs((new_shares / old_shares) - self.adjustment_factor) > 1e-6:
                raise ValueError("adjustment_factor must equal new_shares / old_shares")
        if self.event_type == "cash_dividend":
            if self.adjustment_factor != 1:
                raise ValueError("cash dividends are applied to total-return series; adjustment_factor must remain 1")
            metadata = self.metadata or {}
            try:
                cash = float(metadata["cash_per_share"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("cash_dividend events require cash_per_share")
            if not isfinite(cash) or cash <= 0:
                raise ValueError("cash_per_share must be finite and positive")
            if str(metadata.get("verified") or "").strip().lower() not in {"1", "true", "yes", "verified", "confirmed", "approved"}:
                raise ValueError("cash_dividend events must be verified")
