from __future__ import annotations
from ..models.constituent import Constituent, ConstituentChange

def constituents_on_date(constituents: list[Constituent] | tuple[Constituent, ...], date: str, group_code: str | None = None) -> tuple[str, ...]:
    return tuple(sorted({c.instrument_id for c in constituents if c.active_on(date) and (group_code is None or c.group_code == group_code)}))

def validate_change_log(changes: list[ConstituentChange] | tuple[ConstituentChange, ...]) -> None:
    seen: set[tuple[str, str]] = set()
    for change in changes:
        key = (change.instrument_id, change.effective_date)
        if key in seen:
            raise ValueError(f"duplicate constituent change: {key}")
        seen.add(key)
