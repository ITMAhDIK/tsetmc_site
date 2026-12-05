"""Deterministic, conservative UX-friction signal extraction from Phase 3 evidence."""
from __future__ import annotations

import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable
from uuid import NAMESPACE_URL, uuid5

from analytics_service.semantic_registry import TARGET_IDS
from analytics_service.friction.taxonomy import DETECTION_ALGORITHM_VERSION, POLICY_VERSION

DEFAULT_MIN_CLICKS = 3
DEFAULT_WINDOW_SECONDS = 2.0
DEFAULT_MAX_ENTRIES = 100_000
DEFAULT_MAX_FINDINGS = 2000
DEFAULT_MAX_EVIDENCE_PER_FINDING = 100
DEFAULT_MAX_PROCESSING_SECONDS = 30.0


class FrictionLimitExceeded(RuntimeError):
    """A configured bound was reached; partial output must not be persisted as complete."""


@dataclass(frozen=True)
class FrictionFinding:
    friction_id: str
    finding_key: str
    signal_code: str
    client_instance_id: str
    target_id: str
    classification: str
    severity: str
    first_observed_at: datetime
    last_observed_at: datetime
    occurrence_count: int
    evidence_completeness: str
    timeline_entry_ids: tuple[int, ...]
    associated_loop_ids: tuple[str, ...]
    source_loop_generation: int | None


def _valid_time(value) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _finding(session_id: str, instance: str, target: str, clicks: list[dict], loop_intervals: list[dict]):
    event_ids = [str(row["source_event_id"]) for row in clicks]
    material = "\\n".join((
        DETECTION_ALGORITHM_VERSION, POLICY_VERSION, "repeated_click_burst",
        str(session_id), instance, target, *event_ids,
    ))
    key = hashlib.sha256(material.encode("utf-8")).hexdigest()
    friction_id = str(uuid5(NAMESPACE_URL, "tloomberg-friction:" + str(session_id) + ":" + key))
    first_sequence, last_sequence = int(clicks[0]["client_sequence"]), int(clicks[-1]["client_sequence"])
    associated = sorted({
        str(loop["loop_id"]) for loop in loop_intervals
        if str(loop["client_instance_id"]) == instance
        and int(loop["start_sequence"]) <= first_sequence
        and int(loop["end_sequence"]) >= last_sequence
    })
    generations = {int(loop["source_generation"]) for loop in loop_intervals if str(loop["loop_id"]) in associated}
    return FrictionFinding(
        friction_id=friction_id, finding_key=key, signal_code="repeated_click_burst",
        client_instance_id=instance, target_id=target, classification="candidate", severity="low",
        first_observed_at=clicks[0]["effective_event_time"],
        last_observed_at=clicks[-1]["effective_event_time"],
        occurrence_count=len(clicks), evidence_completeness="trusted_client_claim",
        timeline_entry_ids=tuple(int(row["id"]) for row in clicks),
        associated_loop_ids=tuple(associated),
        source_loop_generation=max(generations) if generations else None,
    )


def _segments(rows: list[dict]):
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        instance = row.get("client_instance_id")
        sequence = row.get("client_sequence")
        if instance is None or sequence is None:
            continue
        grouped[str(instance)].append(row)
    for instance, values in sorted(grouped.items()):
        values.sort(key=lambda row: (int(row["client_sequence"]), int(row.get("timeline_position") or 0)))
        current: list[dict] = []
        previous_sequence = None
        previous_time = None
        for row in values:
            sequence = row.get("client_sequence")
            occurred = row.get("effective_event_time")
            trusted = (
                row.get("chronology_status") == "trusted"
                and row.get("entry_status") == "observed"
                and not bool(row.get("sequence_gap_before"))
                and isinstance(sequence, int) and not isinstance(sequence, bool)
                and _valid_time(occurred)
            )
            if not trusted:
                if current:
                    yield instance, current
                    current = []
                previous_sequence = int(sequence) if isinstance(sequence, int) and not isinstance(sequence, bool) else None
                previous_time = occurred if _valid_time(occurred) else None
                continue
            if previous_sequence is not None and sequence <= previous_sequence:
                if current:
                    yield instance, current
                current = []
            if previous_sequence is not None and sequence > previous_sequence + 1:
                if current:
                    yield instance, current
                current = []
            if previous_time is not None and occurred < previous_time:
                if current:
                    yield instance, current
                current = []
            current.append(row)
            previous_sequence = sequence
            previous_time = occurred
        if current:
            yield instance, current


def detect_friction(
    entries: Iterable[dict], *, analytics_session_id: str,
    valid_loop_intervals: Iterable[dict] = (),
    min_clicks: int = DEFAULT_MIN_CLICKS,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
    max_entries: int = DEFAULT_MAX_ENTRIES,
    max_findings: int = DEFAULT_MAX_FINDINGS,
    max_evidence_per_finding: int = DEFAULT_MAX_EVIDENCE_PER_FINDING,
    max_processing_seconds: float = DEFAULT_MAX_PROCESSING_SECONDS,
) -> list[FrictionFinding]:
    if not 3 <= min_clicks <= 10:
        raise ValueError("min_clicks must be between 3 and 10")
    if not 0.1 <= window_seconds <= 10.0:
        raise ValueError("window_seconds must be between 0.1 and 10")
    if not 1 <= max_entries <= DEFAULT_MAX_ENTRIES:
        raise ValueError("max_entries must be between 1 and 100000")
    if not 1 <= max_findings <= 5000 or not 1 <= max_evidence_per_finding <= 100:
        raise ValueError("friction output bounds are invalid")
    if not 0.1 <= max_processing_seconds <= 120.0:
        raise ValueError("max_processing_seconds must be between 0.1 and 120")

    started_at = time.perf_counter()
    rows = list(entries)
    if len(rows) > max_entries:
        raise FrictionLimitExceeded("timeline_entry_limit_exceeded")
    if time.perf_counter() - started_at > max_processing_seconds:
        raise FrictionLimitExceeded("processing_time_limit_exceeded")
    loops = list(valid_loop_intervals)
    findings: list[FrictionFinding] = []
    seen_keys: set[str] = set()

    for instance, segment in _segments(rows):
        by_target: dict[str, list[dict]] = defaultdict(list)
        seen_events: set[str] = set()
        for row_index, row in enumerate(segment):
            if row_index % 256 == 0 and time.perf_counter() - started_at > max_processing_seconds:
                raise FrictionLimitExceeded("processing_time_limit_exceeded")
            if row.get("event_name") != "click" or row.get("metadata_source") != "user_action":
                continue
            target = row.get("target_id")
            if not isinstance(target, str) or target not in TARGET_IDS:
                continue
            source_event_id = str(row.get("source_event_id") or "")
            if not source_event_id or source_event_id in seen_events:
                continue
            seen_events.add(source_event_id)
            by_target[target].append(row)

        for target, clicks in sorted(by_target.items()):
            index = 0
            while index < len(clicks):
                if time.perf_counter() - started_at > max_processing_seconds:
                    raise FrictionLimitExceeded("processing_time_limit_exceeded")
                start_time = clicks[index]["effective_event_time"]
                end = index + 1
                while end < len(clicks):
                    delta = (clicks[end]["effective_event_time"] - start_time).total_seconds()
                    if delta < 0:
                        break
                    if delta > window_seconds:
                        break
                    end += 1
                burst = clicks[index:end]
                if len(burst) >= min_clicks:
                    if len(burst) > max_evidence_per_finding:
                        raise FrictionLimitExceeded("finding_evidence_limit_exceeded")
                    finding = _finding(analytics_session_id, instance, target, burst, loops)
                    if finding.finding_key not in seen_keys:
                        seen_keys.add(finding.finding_key)
                        findings.append(finding)
                        if len(findings) > max_findings:
                            raise FrictionLimitExceeded("finding_count_limit_exceeded")
                    index = end
                else:
                    index += 1
    return sorted(findings, key=lambda item: (item.first_observed_at, item.friction_id))
