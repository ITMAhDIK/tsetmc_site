# Pro Workspace — Implementation Roadmap and Release Gates

## Product promise

A signed-in Pro subscriber can build a private watchlist of instruments and a private research portfolio of tracked TSETMC identities (companies and investors), inspect observed ownership/value history and relationships, and receive configurable alerts when fresh source disclosures or market snapshots meet their rules.

This is **not** broker custody or trade execution. Tracked investor portfolios are reconstructed from public shareholder disclosures.

## Sequencing

### Phase 0 — Design and threat model
- [x] Read repository baseline, Identity, Commerce, Notification, Ownership and Portfolio contracts.
- [x] Establish new feature branch from main.
- [x] Define product UX, API surface, persistence ownership and privacy model.
- [x] Define explicit valuation, identity-linking and disclosure semantics.
- [x] Document security threat model.
- [ ] Review Identity/Commerce/Notification private contracts in an executable integration environment.

### Phase 1 — Identity and entitlement adapter
- Implement request principal from Identity introspection, preserving 401/403/503 distinction.
- Fetch current Commerce entitlements server-side, with strict timeouts, response validation and no stale positive cache.
- Require premium feature entitlement on every workspace endpoint.
- Add origin/CSRF, body bounds, rate limiting and readiness checks.
- Tests: no session, revoked session, free, active Pro, expired Pro, Commerce timeout and forged user ID/role.

### Phase 2 — Core watchlists
- Multiple named lists, notes, tags, order, pinning, search and quick add/remove.
- Per-user private persistence and tenant isolation.
- Reuse existing instrument search and quote routes.
- Add star next to instrument rows throughout the app and a full watchlist page.
- Tests for idempotency, concurrent duplicate adds, list ownership, route contracts and mobile layout.

### Phase 3 — Followed identities
- Add star next to resolved shareholder groups and investor/company detail pages.
- Follow exact `id_scheme + shareholder_id` or canonical instrument key.
- Save display snapshot separately from canonical key.
- Dedupe using exact canonical key only; use proven Ownership linked-ID evidence.
- Tests for same display name with different IDs, aliases, invalid keys and cross-tenant access.

### Phase 4 — Entity dossier and valuation
- Compose current positions/history from Portfolio API.
- Include valid quantity × valid same-date positive price positions only.
- Deduplicate economic securities by CISIN according to the existing Portfolio contract.
- Display Rial values and optional Toman formatting, disclosure date, valued/unvalued counts, coverage and missingness.
- Chart observed disclosed value; no forward fill, no synthetic zeros and no sale inference across disclosure gaps.

### Phase 5 — Relationship map
- Nodes: followed investors and companies.
- Edges: disclosed ownership and shared-company overlap with source references and date range.
- Add configurable overlap window (default 30 days), recency decay and ownership significance.
- Distinguish observed vs inferred; never state that shared holding proves coordination, control or transaction.
- Include edge evidence drawer and filters by date, sector and minimum strength.

### Phase 6 — Alert engine
- Alert types, bounds, thresholds and cooldowns.
- Trigger only on newly available source snapshots; dedupe by deterministic hash.
- Alert inbox and rule history.
- Reuse Notification Service with idempotency keys and channel preferences.
- Test no repeated notifications on worker restart/replay, stale source, quiet hours and user channel disablement.

### Phase 7 — UI polish and release
- Responsive desktop/mobile dashboard.
- Keyboard accessible star controls and screen-reader labels.
- Empty/error/loading/stale states and API trace correlation.
- Rate/load tests, SAST/dependency scan, backup/restore, production migrations and staging soak.
- Feature flag enabled for Pro accounts only after the API gate is verified.
- Rollback route switch and migration rollback plan reviewed.

## Non-negotiable release gates

1. No Workspace route is reachable without valid Identity session and live Commerce entitlement.
2. Workspace data is private per authenticated UUID; all CRUD is owner-scoped.
3. No direct market DB or Sidecar writes, no cross-database foreign keys.
4. No name-based investor identity resolution.
5. Portfolio totals expose coverage and valuation date, including unknowns.
6. Disclosures are observations, not confirmed transactions.
7. Alert trigger and delivery are idempotent and auditable.
8. Existing API contracts and public pages remain unchanged.
9. CI, security scans, staging and backup/restore verification pass.
10. Public deployment and production subscription cutover are separate operator approvals.

## Product enhancements worth shipping after core

- Portfolio folders/tags and color labels; custom columns and saved filters.
- "Why did this change?" disclosure diff with before/after quantities and exact dates.
- Investor movement heatmap by sector and relative-to-sector performance.
- Ownership concentration and common-holder matrix.
- Event calendar combining corporate actions and disclosure dates.
- Alert digest: daily morning/evening summary with grouped changes, not noisy per-row pings.
- Export dossier PDF/XLSX with data provenance and valuation caveats.
- Scenario notes and thesis checklist per tracked identity.
- Cross-portfolio compare: compare two followed investors' positions and sector allocation.
- "Newly co-held" event: two followed identities appear in same company disclosure window.
- Staleness and confidence labels on every calculated relationship and value metric.
