# Phase 7 — Frontend Design

## Integration point
Reuse the existing static admin console in `docs/saas/admin.html`. The existing Product Analytics tab is retained as the navigation entry but now reads the Phase 7 Feature Store dashboard API instead of the legacy raw-event report endpoints.

## Shared controls
- UTC reporting period selector: 7, 30 or 90 calendar days.
- One shared period is sent to every dashboard endpoint.
- Refresh action reloads all dashboard sections together.

## Presentation
- Executive metric cards with availability and quality labels.
- Engagement metric cards and a daily session-start bar chart (not an event-time interaction series).
- Registered page/tab/panel view tables.
- Navigation metric cards and semantic surface breakdowns.
- Candidate-only friction cards and registered target table.
- Pipeline health tables for session and user rollup jobs and stale materialization count.
- Metadata line with reporting window, data-as-of and materialization freshness.

## States
The UI distinguishes available, suppressed, unavailable and no-data metrics. It never substitutes zero for unavailable values. The UI never renders user/session identifiers or raw payloads.

## Technology
Reuse the repository's existing static HTML/CSS/JavaScript conventions and admin API helper. No new frontend framework or tracking instrumentation is introduced.
