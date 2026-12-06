# Phase 7 — Metric Catalog

All reporting metrics are derived from current, published, fresh Phase 6 Feature Store materializations or existing aggregate worker-health state. Reporting windows are UTC calendar periods. Behavioral values require at least five distinct users.

| Dashboard section | Metric | Source | Semantics / limitation |
|---|---|---|---|
| Overview | Observed sessions | Current session materializations | Count of distinct published sessions; hidden below k=5 distinct users |
| Overview | Navigation events | `session_navigation_count` | Sum of observed navigation events |
| Overview | Navigation steps | `session_navigation_path_length` | Sum of eligible registered navigation observations |
| Overview | Navigation transitions | `session_navigation_transition_count` | Sum of observed semantic transitions |
| Overview | Feature-view events | `session_feature_view_count` | A view is not proof of successful use |
| Overview | Meaningful interactions | `session_feature_interaction_count` | Only the Phase 6 registered interaction definition |
| Overview | Repeated-click candidates | `session_repeated_click_burst_count` | Phase 5 candidate evidence only |
| Engagement | Interaction events | `session_feature_interaction_count` | Aggregate count; producer coverage may be partial |
| Engagement | Navigation path steps | `session_navigation_path_length` | Aggregate count |
| Engagement | Daily sessions | Session materializations grouped by UTC session-start day | Each day independently requires k=5 distinct users; complementary suppression applies. This is a session-start series, not an event-time interaction series |
| Features | Page views | `page_feature_view_count` | Registered page semantic IDs only |
| Features | Tab views | `tab_view_count` | Registered tab semantic IDs only |
| Features | Panel views | `panel_view_count` | Registered panel semantic IDs only |
| Navigation | Unique page/tab/panel counts | Session-scope definitions | Sum of per-session unique counts; not a global unique-entity count |
| Friction | Candidate findings | `session_repeated_click_burst_count` | Repeated-click candidates, not confirmed failure |
| Friction | Candidate occurrences | `session_friction_occurrence_count` | Click occurrences represented by candidate findings |
| Friction | Candidate targets | `target_repeated_click_burst_count` | Registered target identifiers only |
| Data quality | Pending/running/failed/expired jobs | Existing Phase 6 job tables | Operational aggregate counts; no job IDs exposed |
| Data quality | Stale/invalidated materializations | Existing Feature Store table | Aggregate count only |

## Explicitly unavailable or unsupported
- Active duration, total active time and average session duration: Phase 3 projection does not retain reliable active-duration data.
- Confirmed loops, loop candidates, loop duration and repeated navigation patterns: Phase 4 acceptance/methodology remains blocked.
- Confirmed UX failures, dead clicks, failed searches, loading delays, frustration or emotion: producers/classifications are not accepted.
- Returning users, historical user snapshots and user adoption trends over arbitrary date ranges: Phase 6 user rollups are consented-lifetime values, not historical period snapshots.
- Successful feature use, task completion, feature-specific adoption rate and search outcomes: current producers/definitions do not support these claims.
- Raw event count and arbitrary navigation paths: not surfaced from the raw-event pipeline in this dashboard.

A missing or unavailable metric is returned with an explicit availability state and is never converted to zero.
