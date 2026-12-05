from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Mapping, Sequence

from .official_benchmark import OfficialIndexObservation


@dataclass(frozen=True)
class OfficialIndexReference:
    index_key: str
    name: str
    market: str
    source: str
    observations: tuple[OfficialIndexObservation, ...]
    catalogue_payload_sha256: str
    history_payload_sha256: str


def _payload_hash(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def load_tsetmc_sourced_fundai_reference(
    catalogue_payload: Mapping[str, object],
    history_payload: Mapping[str, object],
    index_key: str,
) -> OfficialIndexReference:
    """Load a Fundai history export only when its catalogue marks it TSETMC-sourced.

    This is an offline importer: it performs no network request and never spends
    API credits. Methodology is intentionally not inferred from the source label;
    the caller must supply independently verified methodology to the comparator.
    """
    catalogue_rows = catalogue_payload.get("data")
    history_rows = history_payload.get("data")
    if not isinstance(catalogue_rows, list) or not isinstance(history_rows, list):
        raise ValueError("catalogue and history payloads must contain data arrays")

    matches = [row for row in catalogue_rows
               if isinstance(row, dict) and str(row.get("key")) == index_key]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one catalogue record for index key {index_key}")
    item = matches[0]
    if item.get("source") != "tsetmc":
        raise ValueError("reference is not TSETMC-sourced; Fundai-calculated indices are not official benchmarks")
    market = item.get("market")
    if market not in {"bourse", "farabourse"}:
        raise ValueError("TSETMC reference must identify bourse or farabourse market")
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("official index catalogue name is missing")

    observations = []
    seen = set()
    for row in history_rows:
        if not isinstance(row, dict):
            raise ValueError("history rows must be objects")
        day, value = row.get("date"), row.get("value")
        if not isinstance(day, str) or not isinstance(value, (int, float)):
            raise ValueError("history row requires date and numeric value")
        observation = OfficialIndexObservation(day, float(value))
        if day in seen:
            raise ValueError(f"duplicate official history date: {day}")
        seen.add(day)
        observations.append(observation)
    observations.sort(key=lambda row: row.date)
    if not observations:
        raise ValueError("official index history is empty")

    return OfficialIndexReference(
        index_key=index_key,
        name=name,
        market=market,
        source="tsetmc",
        observations=tuple(observations),
        catalogue_payload_sha256=_payload_hash(catalogue_payload),
        history_payload_sha256=_payload_hash(history_payload),
    )
