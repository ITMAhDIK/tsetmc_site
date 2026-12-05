"""Deterministic, privacy-minimized repeated navigation pattern detection.

Only Phase 3 timeline projections are accepted as input. This module never reads
raw browser payloads and never interprets a pattern as user frustration.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable
from uuid import NAMESPACE_URL, uuid5

from analytics_service.semantic_registry import PAGE_KEYS, TAB_KEYS_BY_PAGE, PANEL_KEYS_BY_PAGE

ALGORITHM_VERSION = "behavioral-loop-v1"
NORMALIZATION_VERSION = "semantic-state-v1"
POLICY_VERSION = "three-complete-occurrences-v1"
NAVIGATION_EVENTS = frozenset({"page_view", "navigation", "tab_change", "panel_view"})
DEFAULT_MIN_REPETITIONS = 3
DEFAULT_MAX_PATTERN_LENGTH = 8
DEFAULT_MAX_CANDIDATES = 500
DEFAULT_MAX_WORK_UNITS = 1_000_000
DEFAULT_MAX_ENTRIES = 100_000


@dataclass(frozen=True, order=True)
class SemanticState:
    page_key: str
    tab_key: str | None = None
    panel_key: str | None = None

    def canonical(self) -> dict:
        return {"page_key": self.page_key, "tab_key": self.tab_key, "panel_key": self.panel_key}


@dataclass(frozen=True)
class StateObservation:
    state: SemanticState
    timeline_entry_id: int
    source_event_id: str
    occurred_at: datetime | None
    client_instance_id: str
    event_name: str
    chronology_status: str
    explicit_user_transition: bool


@dataclass(frozen=True)
class SequenceSegment:
    client_instance_id: str
    observations: tuple[StateObservation, ...]
    completeness: str


@dataclass(frozen=True)
class LoopCandidate:
    pattern: tuple[SemanticState, ...]
    occurrences: tuple[tuple[StateObservation, ...], ...]
    classification: str
    chronology_status: str
    pattern_hash: str
    total_elapsed_seconds: float | None
    average_cycle_duration_seconds: float | None
    minimum_cycle_duration_seconds: float | None
    maximum_cycle_duration_seconds: float | None
    duration_unavailable_reason: str | None


class DetectionLimitExceeded(RuntimeError):
    """A configured work or input bound was reached; output is not complete."""


def normalize_state(row: dict) -> SemanticState | None:
    """Return only registered semantic dimensions; never inspect URL/text/metadata."""
    if row.get("event_name") not in NAVIGATION_EVENTS:
        return None
    page = row.get("page_key")
    if not isinstance(page, str) or page not in PAGE_KEYS:
        return None
    tab = row.get("tab_key")
    panel = row.get("panel_key")
    if tab is not None and tab not in TAB_KEYS_BY_PAGE.get(page, frozenset()):
        return None
    if panel is not None and panel not in PANEL_KEYS_BY_PAGE.get(page, frozenset()):
        return None
    return SemanticState(page, tab, panel)


def canonical_pattern(pattern: Iterable[SemanticState]) -> str:
    return json.dumps([state.canonical() for state in pattern], sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True)


def pattern_hash(pattern: Iterable[SemanticState]) -> str:
    payload = NORMALIZATION_VERSION + "\\n" + canonical_pattern(pattern)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_sequence_segments(entries: Iterable[dict], *, max_entries: int = DEFAULT_MAX_ENTRIES) -> list[SequenceSegment]:
    """Partition by client instance; never compare sequence numbers across instances."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    count = 0
    for row in entries:
        count += 1
        if count > max_entries:
            raise DetectionLimitExceeded("timeline_entry_limit_exceeded")
        instance = row.get("client_instance_id")
        if instance is None:
            continue
        grouped[str(instance)].append(row)

    segments: list[SequenceSegment] = []
    for instance, rows in sorted(grouped.items()):
        # Phase 3 position is retained only as a stable within-instance tie-break.
        rows.sort(key=lambda r: (
            r.get("client_sequence") if r.get("client_sequence") is not None else 2**63,
            r.get("event_order", 0), r.get("id", 0),
        ))
        current: list[StateObservation] = []
        completeness = "complete"

        def flush():
            nonlocal current, completeness
            if len(current) >= 2:
                segments.append(SequenceSegment(instance, tuple(current), completeness))
            current = []
            completeness = "complete"

        previous_sequence = None
        for row in rows:
            status = row.get("chronology_status")
            sequence = row.get("client_sequence")
            invalid = (
                row.get("entry_status") != "observed"
                or status in {"ambiguous", "incomplete", "legacy_unavailable", "clock_skew_suspect"}
                or bool(row.get("sequence_gap_before"))
                or sequence is None
                or (previous_sequence is not None and int(sequence) <= previous_sequence)
            )
            if invalid:
                if current:
                    completeness = "incomplete"
                    flush()
                previous_sequence = int(sequence) if sequence is not None else None
                continue
            if status == "best_effort" and completeness == "complete":
                completeness = "ambiguous"
            previous_sequence = int(sequence)
            state = normalize_state(row)
            if state is None:
                continue
            observation = StateObservation(
                state=state,
                timeline_entry_id=int(row["id"]),
                source_event_id=str(row["source_event_id"]),
                occurred_at=row.get("effective_event_time"),
                client_instance_id=instance,
                event_name=str(row["event_name"]),
                chronology_status=str(status),
                # Phase 2 defines tab_change as explicit user selection. Other
                # visibility/navigation events lack source provenance in Phase 3.
                explicit_user_transition=row.get("event_name") == "tab_change",
            )
            if current and current[-1].state == state:
                # A repeated state without a transition is not a new cycle step.
                continue
            current.append(observation)
        flush()
    return segments


def _primitive_pattern(pattern: tuple[SemanticState, ...]) -> tuple[SemanticState, ...]:
    """Collapse exact repetitions inside a pattern to its shortest primitive root."""
    for width in range(1, len(pattern)):
        if len(pattern) % width == 0 and pattern == pattern[:width] * (len(pattern) // width):
            return pattern[:width]
    return pattern


def _canonical_rotation(pattern: tuple[SemanticState, ...]) -> tuple[SemanticState, ...]:
    """Give cyclic rotations one stable identity without inventing extra occurrences."""
    rotations = [pattern[index:] + pattern[:index] for index in range(len(pattern))]
    return min(rotations, key=canonical_pattern)


def _duration_metrics(occurrences: tuple[tuple[StateObservation, ...], ...]):
    starts = [occ[0].occurred_at for occ in occurrences]
    ends = [occ[-1].occurred_at for occ in occurrences]
    if any(value is None for value in starts + ends):
        return None, None, None, None, "missing_boundary_timestamp"
    if any(starts[i] <= starts[i - 1] for i in range(1, len(starts))):
        return None, None, None, None, "non_monotonic_cycle_boundaries"
    intervals = [(starts[i] - starts[i - 1]).total_seconds() for i in range(1, len(starts))]
    total = (ends[-1] - starts[0]).total_seconds()
    if total < 0 or any(value < 0 for value in intervals):
        return None, None, None, None, "untrusted_duration_order"
    return total, sum(intervals) / len(intervals), min(intervals), max(intervals), None


def generate_candidates(
    segment: SequenceSegment,
    *,
    min_repetitions: int = DEFAULT_MIN_REPETITIONS,
    max_pattern_length: int = DEFAULT_MAX_PATTERN_LENGTH,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    max_work_units: int = DEFAULT_MAX_WORK_UNITS,
) -> list[LoopCandidate]:
    """Find exact, non-overlapping repeated blocks with bounded O(n * L) work."""
    if min_repetitions < 2 or max_pattern_length < 2 or max_candidates < 1 or max_work_units < 1:
        raise ValueError("invalid loop detection bounds")
    observations = segment.observations
    states = tuple(item.state for item in observations)
    n = len(states)
    found: dict[tuple[SemanticState, ...], tuple[int, ...]] = {}
    work = 0

    for width in range(2, min(max_pattern_length, n // 2) + 1):
        positions: dict[tuple[SemanticState, ...], list[int]] = defaultdict(list)
        for start in range(0, n - width + 1):
            work += 1
            if work > max_work_units:
                raise DetectionLimitExceeded("candidate_work_limit_exceeded")
            key = states[start:start + width]
            positions[key].append(start)
        for key, starts in positions.items():
            if len(starts) < 2:
                continue
            primitive = _primitive_pattern(key)
            if primitive != key:
                continue
            selected = []
            next_allowed = -1
            for start in starts:
                if start >= next_allowed:
                    selected.append(start)
                    next_allowed = start + width
            if len(selected) >= 2:
                found[key] = tuple(selected)
                if len(found) > max_candidates:
                    raise DetectionLimitExceeded("candidate_pattern_limit_exceeded")

    # Canonicalize rotations (A-B and B-A describe the same cycle). If the
    # canonical orientation is not a full window at the start/end boundary,
    # retain the rotation with the greatest number of complete occurrences.
    rotations: dict[tuple[SemanticState, ...], list[tuple[tuple[SemanticState, ...], tuple[int, ...]]]] = defaultdict(list)
    for native_pattern, starts in found.items():
        rotations[_canonical_rotation(native_pattern)].append((native_pattern, starts))
    canonical_found = {}
    for canonical, variants in rotations.items():
        native, starts = min(
            variants,
            key=lambda item: (-len(item[1]), item[0] != canonical, item[1][0]),
        )
        canonical_found[canonical] = (native, starts)

    # Prefer maximal repeated patterns when a shorter pattern is an aligned
    # contiguous component of the same occurrences. This suppresses redundant
    # AB/BC/ABC fragments while retaining genuinely distinct nested cycles.
    ordered = sorted(canonical_found.items(),
                     key=lambda item: (-len(item[0]), canonical_pattern(item[0])))
    kept: list[tuple[tuple[SemanticState, ...], tuple[SemanticState, ...], tuple[int, ...]]] = []
    for canonical, (native, starts) in ordered:
        redundant = False
        for _longer_canonical, longer_native, longer_starts in kept:
            if len(longer_native) <= len(native):
                continue
            circular = longer_native + longer_native
            for offset in range(len(longer_native)):
                if circular[offset:offset + len(native)] == native:
                    aligned = tuple(
                        start + offset for start in longer_starts
                        if start + offset + len(native) <= n
                    )
                    if aligned == starts:
                        redundant = True
                        break
            if redundant:
                break
        if not redundant:
            kept.append((canonical, native, starts))

    results = []
    for pattern, native_pattern, starts in kept:
        occurrences = tuple(tuple(observations[start:start + len(native_pattern)]) for start in starts)
        all_explicit = all(item.explicit_user_transition for occurrence in occurrences for item in occurrence)
        all_trusted = all(item.chronology_status == "trusted" for occurrence in occurrences for item in occurrence)
        if segment.completeness == "incomplete":
            classification = "incomplete"
        elif segment.completeness == "ambiguous" or not all_trusted or not all_explicit:
            classification = "ambiguous"
        elif len(occurrences) >= min_repetitions:
            classification = "confirmed"
        else:
            classification = "candidate"
        total, average, minimum, maximum, reason = _duration_metrics(occurrences)
        results.append(LoopCandidate(
            pattern=pattern, occurrences=occurrences, classification=classification,
            chronology_status="trusted" if all_trusted else "ambiguous",
            pattern_hash=pattern_hash(pattern), total_elapsed_seconds=total,
            average_cycle_duration_seconds=average, minimum_cycle_duration_seconds=minimum,
            maximum_cycle_duration_seconds=maximum, duration_unavailable_reason=reason,
        ))
    return results


def detect_loops(entries: Iterable[dict], *, min_repetitions: int = DEFAULT_MIN_REPETITIONS,
                 max_pattern_length: int = DEFAULT_MAX_PATTERN_LENGTH,
                 max_candidates: int = DEFAULT_MAX_CANDIDATES,
                 max_work_units: int = DEFAULT_MAX_WORK_UNITS,
                 max_entries: int = DEFAULT_MAX_ENTRIES) -> list[LoopCandidate]:
    segments = build_sequence_segments(entries, max_entries=max_entries)
    results = []
    work_used = 0
    for segment in segments:
        n = len(segment.observations)
        upper_bound = sum(max(0, n - width + 1)
                          for width in range(2, min(max_pattern_length, n // 2) + 1))
        work_used += upper_bound
        if work_used > max_work_units:
            raise DetectionLimitExceeded("candidate_work_limit_exceeded")
        results.extend(generate_candidates(
            segment, min_repetitions=min_repetitions,
            max_pattern_length=max_pattern_length,
            max_candidates=max(1, max_candidates - len(results)),
            max_work_units=max_work_units,
        ))
        if len(results) > max_candidates:
            raise DetectionLimitExceeded("candidate_pattern_limit_exceeded")
    return results


def loop_uuid(analytics_session_id: str, candidate: LoopCandidate) -> str:
    return str(uuid5(NAMESPACE_URL, ":".join((
        "tloomberg-loop", analytics_session_id, candidate.pattern_hash,
        ALGORITHM_VERSION, POLICY_VERSION,
    ))))
