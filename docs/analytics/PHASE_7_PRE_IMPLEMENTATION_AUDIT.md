# Phase 7 — Pre-Implementation Audit

## Repository and branch isolation
- Repository: `ITMAhDIK/tsetmc_site`.
- Exclusive target: `database-optimizer`.
- Remote branch HEAD verified before implementation: `f581109848977722711e601bcd7f9509c944e9f4`.
- Latest CI on that exact HEAD: [run 47647419045](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47647419045), completed successfully.
- GitHub remote inspection does not expose a local checkout or local working tree. No claim is made about local uncommitted changes.
- All repository writes for this phase are prepared against the current remote tree and will be published only through a compare-and-swap update of `refs/heads/database-optimizer`. No branch creation, PR, merge, rebase, cherry-pick or force update is part of this work.

## Phase 6 acceptance gate
The current `docs/analytics/PHASE_6_ACCEPTANCE_REPORT.md` records **PASS_WITH_LIMITATIONS**, not BLOCKED. It explicitly accepts Phase 6 for downstream UI work that preserves feature availability, provenance, freshness and upstream Phase 4/5 restrictions.

Latest CI evidence on current branch HEAD:
- Analytics unit + PostgreSQL integration + Analytics architecture: **163 passed**.
- Full repository suite: **711 passed, 5 skipped**.
- Phase 6 Feature Store PostgreSQL benchmark and Prometheus configuration validation: successful CI steps.
- Workflow: [47647419045](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47647419045).

The acceptance report's listed limitations remain in force:
1. User-level historical `as_of`/`known_at` snapshots are not implemented; user rollups are current consented-lifetime values.
2. Phase 4 loop-derived features remain unavailable while its methodology gate is blocked.
3. Phase 5 evidence is limited to repeated-click candidates, not confirmed failures.
4. Active duration and other producer-dependent measures are partial/unavailable where telemetry is missing.
5. The benchmark covers pre-seeded user rollups, not raw-event-to-feature end-to-end throughput.
6. Live production Prometheus scraping and alert delivery have not been exercised.

These are accepted scope limitations, not Phase 7 blockers and not bugs to be silently repaired in this phase.

## Architecture findings
- Analytics is an independently deployed service with its own PostgreSQL database.
- Identity is authoritative. Analytics authenticates through `analytics_service.identity.current_user`, which calls Identity's private `POST /internal/introspect` contract using the dedicated service token. No Identity table query or cross-database join is permitted.
- Phase 6 persistence is in `analytics_feature_materializations` and `analytics_feature_values`; definitions are centralized in `analytics_service/feature_store/registry.py`.
- Session materializations are generation-aware and carry publication/freshness, observation-window, definition and source-generation metadata.
- Page/tab/panel/target semantic-scope materializations are per-session projections with registered semantic identifiers.
- User rollups are consented-lifetime values. They must not be presented as if they were date-filtered historical user metrics.
- Phase 4 loop values and session active duration are explicitly unavailable in the current Feature Store.
- Phase 5 friction values are repeated-click candidates only.

## Existing analytics and frontend
- `analytics_service/api.py` already contains older administrative reporting routes over the original analytics event/reporting model (overview, pages, heatmap, funnel, retention, paths). They are not the Phase 6 Feature Store dashboard contract.
- The Phase 7 dashboard uses new, clearly namespaced `/analytics/admin/dashboard/*` routes over Feature Store materializations. It does not duplicate ingestion, timeline reconstruction, loop detection, friction detection or Feature Store computation.
- `docs/saas/admin.html` is the current static admin console. Its existing analytics tab called the older report routes; Phase 7 replaces that tab's data source with the new Feature Store dashboard endpoints.
- Existing append-only `analytics_audit_logs` is available for privileged dashboard access and privacy-query audit. No separate audit system or database is introduced.

## Metric availability decisions
Supported date-filtered metrics are limited to published, fresh Phase 6 session and semantic-scope materializations:
- observed session count;
- navigation count, path length and transitions;
- registered page/tab/panel views;
- feature-view and interaction event counts;
- repeated-click candidate findings and their candidate occurrence/target counts;
- Feature Store worker/job health and materialization freshness indicators.

Not implemented as dashboard metrics:
- active duration, total active time or average session duration;
- confirmed Phase 4 loop counts or navigation-loop patterns;
- confirmed technical failures, frustration or emotional-state inference;
- user-level historical/returning-user metrics over arbitrary date ranges;
- feature completion or successful feature use inferred from a view;
- arbitrary URL/path or raw-event sequence reporting in this dashboard.

## Security and anti-differencing design
- Dashboard access requires `analytics.read`, an Identity admin/superadmin role, enabled privileged MFA and a verification timestamp no older than 15 minutes.
- Every dashboard endpoint enforces the policy server-side.
- Behavioral aggregates require at least five distinct users. Session counts are never treated as a substitute for distinct-user count.
- A single suppressed dimension/day is paired with complementary suppression of a visible cell.
- Only fixed UTC calendar presets (7, 30 and 90 days) are accepted. A global 24-hour query-window ledger in the append-only audit log rejects a different overlapping reporting window. Same-window dashboard sections are allowed.
- The dashboard does not expose user/session identifiers, raw events, event payloads, or individual timelines.

## Initial implementation boundary
Phase 7 adds an aggregate query/presentation layer and its tests/documentation only. No Phase 3–6 worker, feature definition, migration ownership, or data producer is changed. No unrelated finance, market-data, portfolio, ownership, investor-network, screener, index or payment code is in scope.
