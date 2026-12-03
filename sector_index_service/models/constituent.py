from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Constituent:
    ins_code: str
    group_code: str
    valid_from: str
    valid_to: str | None = None

    def __post_init__(self):
        if not self.ins_code or not self.group_code or not self.valid_from:
            raise ValueError("constituent identity and valid_from are required")
        try:
            date.fromisoformat(self.valid_from)
        except ValueError:
            raise ValueError("valid_from must be Gregorian YYYY-MM-DD") from None
        if self.valid_to:
            try:
                date.fromisoformat(self.valid_to)
            except ValueError:
                raise ValueError("valid_to must be Gregorian YYYY-MM-DD") from None
            if self.valid_to <= self.valid_from:
                raise ValueError("valid_to is exclusive and must be after valid_from")

    def active_on(self, day: str) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day < self.valid_to)
