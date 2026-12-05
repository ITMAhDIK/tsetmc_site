# Phase 6 — Data Quality

Availability and quality are separate fields.

## Availability
available, unavailable, insufficient_data, incomplete_observation, ambiguous_source, stale, suppressed, invalid.

A non-available feature has a null value and stable reason code. Zero is emitted only where a supported source projection and definition justify a count of zero. Missing Phase 5 generation produces unavailable friction values, not zero. Phase 4 loop features are unavailable because Phase 4 acceptance is BLOCKED.

## Quality
Quality records status, eligible observation count, excluded observation count, missing source count, coverage ratio, denominator and notes. Client sequence gaps lower quality for adjacency-dependent features; action/search/filter/sort/export and feature-view counts are explicitly marked partial because producer coverage is surface-limited. Coverage ratio remains null when no valid denominator exists. Open/unknown session end is represented as partial observation; elapsed session time is never labelled active time.

## Exclusions
Ambiguous, incomplete, clock-skew-suspect, legacy-unavailable, unobserved and unregistered semantic rows are excluded from calculations. Cross-instance ordering is never synthesized.
