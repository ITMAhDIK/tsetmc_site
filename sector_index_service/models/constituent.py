from __future__ import annotations
from dataclasses import dataclass
from datetime import date

@dataclass(frozen=True)
class Constituent:
    instrument_id: str
    group_code: str
    effective_from: str
    effective_to: str | None = None
    eligible: bool = True
    exclusion_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.instrument_id or not self.group_code:
            raise ValueError("instrument_id and group_code are required")
        start = date.fromisoformat(self.effective_from)
        end = date.fromisoformat(self.effective_to) if self.effective_to else None
        if end is not None and end < start:
            raise ValueError("effective_to cannot precede effective_from")
        if not self.eligible and not (self.exclusion_reason or "").strip():
            raise ValueError("ineligible constituent requires an exclusion_reason")

    def active_on(self, date: str) -> bool:
        return self.effective_from <= date and (self.effective_to is None or date <= self.effective_to) and self.eligible

@dataclass(frozen=True)
class ConstituentChange:
    instrument_id: str
    effective_date: str
    action: str
    reason: str
    source: str | None = None

    def __post_init__(self) -> None:
        if self.action not in {"add", "remove", "group_change", "eligibility_change"}:
            raise ValueError(f"unsupported constituent action: {self.action}")
        if not self.reason.strip():
            raise ValueError("constituent change requires an auditable reason")
