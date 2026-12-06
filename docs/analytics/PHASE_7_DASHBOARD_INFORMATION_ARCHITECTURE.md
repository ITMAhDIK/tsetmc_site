# Phase 7 — Dashboard Information Architecture

## Navigation
The dashboard is embedded in the existing authenticated admin console under the Product Analytics section. It contains six read-only views:
1. Executive overview
2. Engagement
3. Feature and registered-surface views
4. Navigation
5. UX friction candidates
6. Data quality and pipeline health

The current implementation presents these sections as a unified page with shared period selection and clear section panels. It does not add individual-user drill-down or exports.

## Shared reporting controls
- UTC calendar presets: 7 days, 30 days and 90 days.
- No arbitrary custom date range or user-supplied dimension filters in the initial release.
- Every panel uses the same reporting period.
- A different overlapping reporting window may be temporarily suppressed by the privacy query-composition guard.

## Executive overview
Displays observed sessions, navigation events/steps/transitions, feature-view events, interactions and repeated-click candidates. Active duration and Phase 4 loop values are visibly unavailable, not zero.

## Engagement
Displays supported interaction/navigation aggregates and a daily interaction series. Days with fewer than five distinct users are suppressed; complementary suppression hides another visible day when needed.

## Feature adoption
The current source supports registered page, tab and panel views, not proof of successful feature use or completion. The UI therefore labels these as observed surface views and shows only registered semantic identifiers.

## Navigation
Displays navigation counts, path length, transitions, and registered page/tab/panel views. Navigation sequences and loop analytics are not reconstructed in Phase 7. Phase 4 remains authoritative and unavailable while its gate is blocked.

## UX friction
Displays repeated-click findings as low-severity candidates, with candidate-only wording. No emotion, frustration or confirmed technical-failure inference is shown.

## Data quality
Displays session and user-rollup worker queue states, expired leases, stale/invalidated materialization counts, reporting-window coverage and accepted limitations. It does not expose secrets, payloads, identifiers or job-level records.
