"""Investor Behavioral Affinity engine.

This measures co-movement in disclosed ownership changes. It never claims to
observe an exchange trade: source observations are inferred signals.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
import math
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "1"
TRUSTED_IDENTITY_STATUSES = {"verified_same_source_row", "inferred_exact_match"}
STABLE_ID_SCHEMES = {"share_id", "holder_id"}


def parse_date(value: Any) -> date | None:
    if value is None:
        return None
    raw = str(value).strip().replace("/", "-")
    if len(raw) == 8 and raw.isdigit():
        raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    try:
        return date.fromisoformat(raw[:10])
    except (TypeError, ValueError):
        return None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return str(value).strip().lower() not in {"", "none", "null", "nan", "[]", "{}"}


@dataclass(frozen=True)
class InvestorEvent:
    investor_key: str
    id_scheme: str
    shareholder_id: int
    ins_code: str
    symbol: str
    sector_code: str | None
    sector_name: str | None
    direction: str
    start_date: date
    end_date: date
    identity_confidence: float
    source_confidence: float
    shareholder_name: str | None = None
    shareholder_type: str | None = None
    source_row_id: int | None = None
    observation_count: int = 1


@dataclass
class RelationshipAccumulator:
    investor_a: str
    investor_b: str
    positive_raw: float = 0.0
    opposition_raw: float = 0.0
    same_instrument_count: int = 0
    same_sector_count: int = 0
    buy_buy_count: int = 0
    sell_sell_count: int = 0
    opposed_count: int = 0
    first_evidence_date: date | None = None
    last_evidence_date: date | None = None
    weighted_identity_confidence: float = 0.0
    confidence_weight: float = 0.0
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def add(self, evidence: dict[str, Any], *, evidence_limit: int = 50) -> None:
        contribution = float(evidence["contribution"])
        if contribution >= 0:
            self.positive_raw += contribution
        else:
            self.opposition_raw += abs(contribution)
        if evidence["evidence_type"] == "same_instrument":
            self.same_instrument_count += 1
        else:
            self.same_sector_count += 1
        if evidence["direction_a"] == evidence["direction_b"] == "increase":
            self.buy_buy_count += 1
        elif evidence["direction_a"] == evidence["direction_b"] == "decrease":
            self.sell_sell_count += 1
        else:
            self.opposed_count += 1
        observed = max(evidence["event_date_a"], evidence["event_date_b"])
        self.first_evidence_date = min(self.first_evidence_date or observed, observed)
        self.last_evidence_date = max(self.last_evidence_date or observed, observed)
        weight = abs(contribution)
        self.weighted_identity_confidence += float(evidence["identity_confidence"]) * weight
        self.confidence_weight += weight
        self.evidence.append(evidence)
        if len(self.evidence) > evidence_limit * 2:
            self.evidence.sort(
                key=lambda row: (abs(row["contribution"]), row["event_date_a"], row["event_date_b"]),
                reverse=True,
            )
            del self.evidence[evidence_limit:]

    def to_record(self, *, score_scale: float = 3.0,
                  opposition_penalty: float = 0.5) -> dict[str, Any]:
        raw = max(0.0, self.positive_raw - self.opposition_raw * opposition_penalty)
        identity_conf = self.weighted_identity_confidence / self.confidence_weight if self.confidence_weight else 0.0
        confidence = max(0.0, min(1.0, identity_conf * (1.0 - math.exp(-self.positive_raw / 1.5))))
        evidence = sorted(
            self.evidence,
            key=lambda row: (abs(row["contribution"]), row["event_date_a"], row["event_date_b"]),
            reverse=True,
        )[:50]
        return {
            "investor_a": self.investor_a, "investor_b": self.investor_b,
            "raw_score": raw, "positive_raw_score": self.positive_raw,
            "opposition_raw_score": self.opposition_raw,
            "normalized_score": normalized_score(raw, score_scale),
            "confidence_score": confidence, "identity_confidence": identity_conf,
            "same_instrument_count": self.same_instrument_count,
            "same_sector_count": self.same_sector_count,
            "buy_buy_count": self.buy_buy_count, "sell_sell_count": self.sell_sell_count,
            "opposed_count": self.opposed_count,
            "first_evidence_date": self.first_evidence_date.isoformat() if self.first_evidence_date else None,
            "last_evidence_date": self.last_evidence_date.isoformat() if self.last_evidence_date else None,
            "evidence": evidence,
        }


def normalized_score(raw_score: float, scale: float = 3.0) -> float:
    """Map unbounded non-negative evidence to a display score in [0, 100)."""
    if not math.isfinite(float(raw_score)) or raw_score <= 0:
        return 0.0
    if not math.isfinite(float(scale)) or scale <= 0:
        raise ValueError("scale must be positive and finite")
    return min(100.0 * (1.0 - math.exp(-float(raw_score) / float(scale))), 100.0 - 1e-12)


def _identity_for_row(row: Mapping[str, Any]) -> tuple[str, int, float] | None:
    status_value = row.get("canonical_status")
    if status_value is not None:
        status = str(status_value).strip()
        scheme = str(row.get("canonical_scheme") or "").strip()
        if status not in TRUSTED_IDENTITY_STATUSES or scheme not in STABLE_ID_SCHEMES:
            return None
        try:
            investor_id = int(row.get("canonical_id"))
        except (TypeError, ValueError, OverflowError):
            return None
        return scheme, investor_id, 1.0 if status == "verified_same_source_row" else 0.78
    scheme = str(row.get("id_scheme") or "").strip()
    status = str(row.get("identity_status") or "").strip()
    if scheme not in STABLE_ID_SCHEMES or status not in TRUSTED_IDENTITY_STATUSES:
        return None
    try:
        investor_id = int(row.get("shareholder_id"))
    except (TypeError, ValueError, OverflowError):
        return None
    return scheme, investor_id, 1.0 if status == "verified_same_source_row" else 0.72


def merge_episodes(events: Iterable[InvestorEvent], *, episode_gap_days: int = 5) -> list[InvestorEvent]:
    """Merge adjacent same-direction observations into one independent episode."""
    ordered = sorted(events, key=lambda e: (e.investor_key, e.ins_code, e.direction, e.start_date, e.end_date))
    merged: list[InvestorEvent] = []
    for event in ordered:
        if merged:
            prev = merged[-1]
            gap = (event.start_date - prev.end_date).days
            if (prev.investor_key == event.investor_key and prev.ins_code == event.ins_code
                    and prev.direction == event.direction and gap <= episode_gap_days):
                count = prev.observation_count + event.observation_count
                merged[-1] = InvestorEvent(
                    investor_key=prev.investor_key, id_scheme=prev.id_scheme,
                    shareholder_id=prev.shareholder_id, ins_code=prev.ins_code,
                    symbol=prev.symbol, sector_code=prev.sector_code or event.sector_code,
                    sector_name=prev.sector_name or event.sector_name, direction=prev.direction,
                    start_date=min(prev.start_date, event.start_date),
                    end_date=max(prev.end_date, event.end_date),
                    identity_confidence=min(prev.identity_confidence, event.identity_confidence),
                    source_confidence=(prev.source_confidence * prev.observation_count
                                       + event.source_confidence * event.observation_count) / count,
                    shareholder_name=prev.shareholder_name or event.shareholder_name,
                    shareholder_type=prev.shareholder_type or event.shareholder_type,
                    source_row_id=prev.source_row_id, observation_count=count,
                )
                continue
        merged.append(event)
    return merged


def build_events(
    rows: Iterable[Mapping[str, Any]],
    sector_registry: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    as_of_date: date | str | None = None,
    max_observation_gap_days: int = 7,
    episode_gap_days: int = 5,
) -> tuple[list[InvestorEvent], dict[str, dict[str, Any]], dict[str, int]]:
    """Build conservative ownership-change episodes; never infer first-entry buys."""
    registry = sector_registry or {}
    as_of = parse_date(as_of_date) if as_of_date else None
    raw_events: list[InvestorEvent] = []
    nodes: dict[str, dict[str, Any]] = {}
    counts = {
        "input_rows": 0, "eligible_change_rows": 0, "excluded_first_or_unknown": 0,
        "excluded_identity": 0, "excluded_corporate_action": 0,
        "excluded_gap_or_anomaly": 0, "excluded_invalid": 0,
    }
    for row in rows:
        counts["input_rows"] += 1
        direction = str(row.get("change_type") or "").strip().lower()
        calc = str(row.get("change_calculation_status") or "").strip().lower()
        if direction not in {"increase", "decrease"}:
            counts["excluded_first_or_unknown"] += 1
            continue
        if calc != "consecutive_observations":
            if calc in {"spans_gap", "previous_unknown_after_not_disclosed"}:
                counts["excluded_gap_or_anomaly"] += 1
            else:
                counts["excluded_first_or_unknown"] += 1
            continue
        available = row.get("data_available")
        if available is not None and str(available).strip() not in {"1", "1.0", "True", "true"}:
            counts["excluded_invalid"] += 1
            continue
        if _present(row.get("corporate_action")):
            counts["excluded_corporate_action"] += 1
            continue
        ratio = _number(row.get("corporate_action_ratio"))
        if ratio is not None and abs(ratio - 1.0) > 1e-9:
            counts["excluded_corporate_action"] += 1
            continue
        if _present(row.get("anomaly_flags")):
            counts["excluded_gap_or_anomaly"] += 1
            continue
        previous, observed = parse_date(row.get("previous_date")), parse_date(row.get("date"))
        if previous is None or observed is None or observed <= previous:
            counts["excluded_invalid"] += 1
            continue
        if as_of and observed > as_of:
            continue
        gap = _number(row.get("gap_trading_days"))
        if gap is not None and gap > max_observation_gap_days:
            counts["excluded_gap_or_anomaly"] += 1
            continue
        change = _number(row.get("shares_change"))
        if change is None or change == 0 or (direction == "increase" and change < 0) or (direction == "decrease" and change > 0):
            counts["excluded_invalid"] += 1
            continue
        identity = _identity_for_row(row)
        if identity is None:
            counts["excluded_identity"] += 1
            continue
        scheme, investor_id, identity_conf = identity
        ins_code = str(row.get("ins_code") or "").strip()
        if not ins_code:
            counts["excluded_invalid"] += 1
            continue
        sector = registry.get(ins_code, {})
        key = f"{scheme}:{investor_id}"
        source_conf = math.exp(-(gap - 1) / 3.0) if gap is not None and gap > 1 else 1.0
        name = row.get("canonical_name") or row.get("shareholder_name")
        node = nodes.setdefault(key, {
            "investor_key": key, "id_scheme": scheme, "shareholder_id": investor_id,
            "display_name": str(name).strip() if _present(name) else None,
            "shareholder_type": row.get("shareholder_type"), "event_count": 0,
        })
        if not node["display_name"] and _present(name):
            node["display_name"] = str(name).strip()
        raw_events.append(InvestorEvent(
            investor_key=key, id_scheme=scheme, shareholder_id=investor_id,
            ins_code=ins_code, symbol=str(row.get("symbol") or ins_code),
            sector_code=str(sector.get("cSecVal") or "").strip() or None,
            sector_name=str(sector.get("lSecVal") or "").strip() or None,
            direction=direction, start_date=previous, end_date=observed,
            identity_confidence=identity_conf, source_confidence=source_conf,
            shareholder_name=str(name).strip() if _present(name) else None,
            shareholder_type=str(row.get("shareholder_type") or "").strip() or None,
            source_row_id=int(row["id"]) if row.get("id") is not None else None,
        ))
        counts["eligible_change_rows"] += 1
    episodes = merge_episodes(raw_events, episode_gap_days=episode_gap_days)
    for event in episodes:
        nodes[event.investor_key]["event_count"] += 1
    counts["event_episodes"] = len(episodes)
    counts["investors_with_events"] = len(nodes)
    return episodes, nodes, counts


def _midpoint(event: InvestorEvent) -> date:
    return event.start_date + (event.end_date - event.start_date) / 2


def _interval_distance(a: InvestorEvent, b: InvestorEvent) -> int:
    if a.end_date < b.start_date:
        return (b.start_date - a.end_date).days
    if b.end_date < a.start_date:
        return (a.start_date - b.end_date).days
    return 0


def compute_relationships(
    events: Iterable[InvestorEvent],
    *,
    as_of_date: date | str | None = None,
    proximity_days: int = 30,
    proximity_tau_days: float = 15.0,
    recency_half_life_days: float = 90.0,
    score_scale: float = 3.0,
    opposition_penalty: float = 0.5,
    evidence_limit_per_edge: int = 50,
    max_instrument_candidates_per_event: int = 1000,
    max_sector_candidates_per_event: int = 20,
) -> list[dict[str, Any]]:
    """Build a sparse undirected graph from event episodes."""
    if proximity_days < 0 or proximity_tau_days <= 0 or recency_half_life_days <= 0:
        raise ValueError("time parameters must be positive (proximity_days may be zero)")
    if score_scale <= 0 or opposition_penalty < 0:
        raise ValueError("score_scale must be positive and opposition_penalty non-negative")
    if max_instrument_candidates_per_event < 1 or max_sector_candidates_per_event < 1:
        raise ValueError("candidate limits must be positive")
    materialized = list(events)
    if as_of_date is None:
        as_of = max((_midpoint(e) for e in materialized), default=date.today())
    else:
        as_of = parse_date(as_of_date)
        if as_of is None:
            raise ValueError("as_of_date must be a valid Gregorian date")
    accumulators: dict[tuple[str, str], RelationshipAccumulator] = {}

    def compare_group(group: list[InvestorEvent], evidence_type: str) -> None:
        group.sort(key=lambda e: (_midpoint(e), e.investor_key, e.ins_code))
        midpoints = [_midpoint(e) for e in group]
        cap = max_instrument_candidates_per_event if evidence_type == "same_instrument" else max_sector_candidates_per_event
        for i, left in enumerate(group):
            right_end = bisect_right(midpoints, midpoints[i] + timedelta(days=proximity_days), lo=i + 1)
            window_size = right_end - i - 1
            if window_size <= cap * 4:
                indices = range(i + 1, right_end)
            else:
                sample_size = cap * 4
                step = window_size / sample_size
                indices = (i + 1 + min(window_size - 1, int((k + 0.5) * step)) for k in range(sample_size))
            candidates = []
            for j in indices:
                right = group[j]
                if right.investor_key == left.investor_key:
                    continue
                if evidence_type == "same_sector" and left.ins_code == right.ins_code:
                    continue
                if _interval_distance(left, right) > proximity_days:
                    continue
                candidates.append(right)
                if len(candidates) >= cap:
                    break
            for right in candidates:
                distance = _interval_distance(left, right)
                pair = tuple(sorted((left.investor_key, right.investor_key)))
                if pair[0] == pair[1]:
                    continue
                a, b = (left, right) if left.investor_key == pair[0] else (right, left)
                same = a.direction == b.direction
                if evidence_type == "same_instrument":
                    base = 1.0 if same and a.direction == "increase" else 0.60 if same else -0.35
                else:
                    base = 0.20 if same and a.direction == "increase" else 0.12 if same else -0.08
                temporal = math.exp(-distance / proximity_tau_days)
                date_a, date_b = _midpoint(a), _midpoint(b)
                age = max(0, (as_of - max(date_a, date_b)).days)
                recency = 2.0 ** (-age / recency_half_life_days)
                identity_conf = a.identity_confidence * b.identity_confidence
                source_conf = a.source_confidence * b.source_confidence
                contribution = base * temporal * recency * identity_conf * source_conf
                acc = accumulators.setdefault(pair, RelationshipAccumulator(pair[0], pair[1]))
                acc.add({
                    "evidence_type": evidence_type,
                    "ins_code": a.ins_code if evidence_type == "same_instrument" else None,
                    "symbol_a": a.symbol, "symbol_b": b.symbol,
                    "sector_code": a.sector_code if evidence_type == "same_sector" else None,
                    "sector_name": a.sector_name if evidence_type == "same_sector" else None,
                    "direction_a": a.direction, "direction_b": b.direction,
                    "start_date_a": a.start_date.isoformat(), "end_date_a": a.end_date.isoformat(),
                    "start_date_b": b.start_date.isoformat(), "end_date_b": b.end_date.isoformat(),
                    "event_date_a": date_a, "event_date_b": date_b, "distance_days": distance,
                    "temporal_weight": temporal, "recency_weight": recency,
                    "identity_confidence": identity_conf, "source_confidence": source_conf,
                    "contribution": contribution,
                    "observation_count_a": a.observation_count, "observation_count_b": b.observation_count,
                }, evidence_limit=evidence_limit_per_edge)

    by_instrument: dict[str, list[InvestorEvent]] = defaultdict(list)
    by_sector: dict[str, list[InvestorEvent]] = defaultdict(list)
    for event in materialized:
        by_instrument[event.ins_code].append(event)
        if event.sector_code:
            by_sector[event.sector_code].append(event)
    for group in by_instrument.values():
        compare_group(group, "same_instrument")
    for group in by_sector.values():
        compare_group(group, "same_sector")
    records = [
        acc.to_record(score_scale=score_scale, opposition_penalty=opposition_penalty)
        for acc in accumulators.values()
    ]
    records = [row for row in records if row["raw_score"] > 0]
    records.sort(key=lambda row: (row["normalized_score"], row["raw_score"], row["investor_a"], row["investor_b"]), reverse=True)
    return records
