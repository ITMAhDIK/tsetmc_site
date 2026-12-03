from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum


class MembershipConfidence(str, Enum):
    VERIFIED="verified"
    SOURCE_CONFIRMED="source_confirmed"
    INFERRED="inferred"
    INCOMPLETE="incomplete"
    UNSUPPORTED="unsupported"


@dataclass(frozen=True)
class Constituent:
    ins_code:str
    group_code:str
    valid_from:str
    valid_to:str|None=None

    def __post_init__(self):
        if not self.ins_code or not self.group_code or not self.valid_from:
            raise ValueError("constituent identity and valid_from are required")
        try: date.fromisoformat(self.valid_from)
        except ValueError: raise ValueError("valid_from must be Gregorian YYYY-MM-DD") from None
        if self.valid_to:
            try: date.fromisoformat(self.valid_to)
            except ValueError: raise ValueError("valid_to must be Gregorian YYYY-MM-DD") from None
            if self.valid_to<=self.valid_from:
                raise ValueError("valid_to is exclusive and must be after valid_from")

    def active_on(self,day):
        return self.valid_from<=day and (self.valid_to is None or day<self.valid_to)


@dataclass(frozen=True)
class SectorIndexConstituent:
    index_id:str
    sector_code:str
    ins_code:str
    valid_from:str
    valid_to:str|None=None
    initial_weight:str|None=None
    adjustment_factor:str="1"
    membership_source:str=""
    membership_confidence:MembershipConfidence=MembershipConfidence.SOURCE_CONFIRMED
    valid_to_source_reference:str|None=None
    valid_to_confidence:MembershipConfidence|None=None

    def __post_init__(self):
        if not all((self.index_id,self.sector_code,self.ins_code,self.valid_from)):
            raise ValueError("index_id, sector_code, ins_code and valid_from are required")
        try:
            start=date.fromisoformat(self.valid_from)
            end=date.fromisoformat(self.valid_to) if self.valid_to else None
        except ValueError: raise ValueError("membership dates must be Gregorian YYYY-MM-DD") from None
        if end and end<=start: raise ValueError("valid_to is exclusive and must be after valid_from")
        factor=Decimal(str(self.adjustment_factor))
        if not factor.is_finite() or factor<=0: raise ValueError("adjustment_factor must be finite and positive")
        if self.initial_weight is not None:
            weight=Decimal(str(self.initial_weight))
            if not weight.is_finite() or weight<0 or weight>1:
                raise ValueError("initial_weight must be in [0,1]")
        if not self.membership_source.strip(): raise ValueError("membership_source provenance is required")
        if not isinstance(self.membership_confidence,MembershipConfidence):
            raise ValueError("invalid membership confidence")
        if self.valid_to and not self.valid_to_source_reference:
            raise ValueError("a closed membership interval requires valid_to_source_reference")
        if self.valid_to_confidence is not None and not isinstance(self.valid_to_confidence,MembershipConfidence):
            raise ValueError("invalid valid_to_confidence")

    @property
    def index_family(self):
        return self.index_id.rsplit(":",1)[-1]

    def active_on(self,day):
        return self.valid_from<=day and (self.valid_to is None or day<self.valid_to)
