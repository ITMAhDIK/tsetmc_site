# Pro User Workspace — Design and Delivery Contract

Branch: `feat/pro-watchlist-identity-portfolio`
Base: `main` at `3c8bdb5cc5e85012bd099d17cf5481797e08ea6e`

## Product goal

Deliver a private, durable workspace for paid users that combines:
1. **واچ‌لیست** — multiple named lists of market instruments, with price/volume/technical and corporate-action alerts.
2. **پورتفوی من** — a research tracker for TSETMC identities, not a broker account or a user's self-reported financial holdings. It tracks companies and real/legal or natural-person investors using canonical exchange identity keys.

The same workspace powers starred actions wherever resolved holders appear. The star saves the exact stable backend identity, never a display name.

## Product experience

### Main navigation
- واچ‌لیست: multiple lists (e.g. روزانه، میان‌مدت، صنعت خودرو), pinned items, sorting, tags, private notes, compact quote cards, alert state.
- پورتفوی من: summary dashboard, followed identities, watch activity, network/relationship explorer, alert inbox.
- آلارم‌ها: enabled/paused rules, delivery preferences, event history and explainable trigger payloads.

### Following an entity
A star button appears next to an identity-resolved shareholder row and on investor/company detail pages.
- Investor key: `(id_scheme, shareholder_id)`; preserve the exact source key and any explicitly proven identity links returned by Ownership.
- Company key: canonical instrument identity (prefer CISIN/ISIN where available; otherwise market source instrument code plus market namespace).
- Store an optional display-name snapshot for presentation only. Never use names or fuzzy similarity to merge identities.
- Add/remove is idempotent and scoped to the authenticated user.
- Offer a note, folder/tag and alert preset after following, without blocking the star action.

### Identity dossier
For each tracked identity:
- Current disclosed positions, ownership percentages and disclosed company count.
- Observed total portfolio value in Rial, with valuation coverage and as-of date.
- Position value contributions, concentration (top 5/top 10), sector exposure and largest changes.
- Historical observed-value curve and disclosed holding timeline.
- Ownership changes classified conservatively (first observation, net increase/decrease, capital action, change after disclosure gap, identity conflict).
- Links to stocks, other tracked holders, and shared-company relationships.
- Data-quality banner: last observation, missing price/quantity count, identity resolution level, disclosure gaps and source provenance.

### Relationships
Build a graph from shared disclosed holdings and co-movement in dated disclosures:
- Investor ↔ company edges are direct observed ownership evidence.
- Investor ↔ investor edges arise only from one or more shared companies in a configurable time window; show the companies, overlap dates and evidence strength.
- Optional second-order graph traversal is labelled inferred, never a proven beneficial-ownership/control relationship.
- Score by overlap breadth, ownership significance and recency decay. Show the score ingredients, not just a black-box number.
- Do not infer coordination, common control or transactions from coincident disclosures.

### Alerts
User-configurable rules:
- New disclosed position / position removed from latest disclosure.
- Shares or ownership percentage change above a threshold.
- Disclosed portfolio value crosses a Rial threshold or changes by a percent.
- Identity appears among shareholders of a selected company.
- Company enters/leaves user's tracked investor's portfolio.
- Shared-company relationship appears, strengthens or weakens.
- Instrument price/volume threshold, daily move, unusual volume, corporate action, trading halt/resumption.
- Data quality: a tracked entity has not been refreshed, or coverage falls below a threshold.

Each rule supports scope, threshold, comparison window, cooldown, active/pause, channel selection and quiet hours. Trigger from a new verified source snapshot, deduplicate by (rule, source event/snapshot), and store an auditable explanation. A disclosure-based change must be labelled as a change in observed holdings, **not an exchange execution**.

Notification delivery reuses Notification Service. The workspace owns alert rules and trigger evaluation; Notification owns inbox, channel preferences, delivery attempts and retries. In-app is default; email/SMS require verified contact and channel preferences.

## Architecture and ownership

- New service package: `user_workspace_service/`, independently deployable FastAPI app plus worker.
- Durable workspace data: dedicated PostgreSQL database owned only by Workspace. Do not store user-owned rows in the rebuildable Market Sidecar.
- Authentication: same-origin HttpOnly session cookie or bearer token; Workspace calls Identity private `POST /internal/introspect` and fails closed.
- Entitlement: Workspace calls Commerce private `GET /internal/users/{user_id}/entitlements` and requires the configured Pro feature entitlement. Never trust client-supplied `user_id`, role, subscription status or `is_pro`.
- Market facts: call existing Ownership, Portfolio and Market Data APIs; do not connect directly to or write the source market DB or Sidecar. Reuse current portfolio valuation and identity resolution semantics.
- Delivery: enqueue notifications through Notification Service's private authenticated ingest endpoint with idempotency keys.
- Browser: existing same-origin Edge route `/api/v1/workspace/*` to Workspace API. UI gating is a convenience only; server enforces entitlement on every read/write/export and WebSocket if added.
- Do not create cross-database foreign keys or joins. Use stable UUIDs and explicit versioned HTTP contracts.
- Every new database table must document owner, source of truth, retention, rebuildability and migration behavior.

## Initial API surface

All routes are authenticated and Pro-entitled except health/readiness:
- `GET /workspace/summary`
- `GET|POST /workspace/watchlists`
- `GET|PATCH|DELETE /workspace/watchlists/{list_id}`
- `POST|DELETE /workspace/watchlists/{list_id}/symbols/{symbol}`
- `GET|POST /workspace/entities` (follow/list; exact identity key)
- `DELETE /workspace/entities/{entity_id}`
- `GET /workspace/entities/{entity_id}/dossier`
- `GET /workspace/entities/{entity_id}/relationships`
- `GET /workspace/entities/{entity_id}/history`
- `GET|POST /workspace/alerts`
- `PATCH|DELETE /workspace/alerts/{alert_id}`
- `GET /workspace/alert-events`
- `GET|PATCH /workspace/preferences`

Use cursor pagination, bounded limits, strict schemas, request-size caps, rate limits, CSRF protection for cookie-authenticated mutations and audit events for writes.

## Storage model

- `workspace_watchlists`: user_id, id, name, sort_order, created_at, updated_at.
- `workspace_watchlist_symbols`: list_id, user_id, instrument_key, symbol_snapshot, note, tags, position, created_at; unique (list_id, instrument_key).
- `workspace_entities`: user_id, id, entity_type, id_scheme, shareholder_id, instrument_key, stable_entity_key, display_snapshot, note, created_at; strict CHECK constraints for entity-specific key shapes and unique (user_id, stable_entity_key).
- `workspace_entity_folders` and `workspace_entity_folder_memberships`: organization and labels.
- `workspace_alert_rules`: user_id, scope, entity/list reference, event_type, threshold JSON, cooldown, channels, quiet hours, is_enabled, created_at, updated_at.
- `workspace_alert_events`: rule_id, user_id, deterministic event_key, source_event_ref, observed_at, payload, delivery_status; unique (rule_id, event_key).
- `workspace_entity_snapshots`: entity_id, as_of_date, observed_value_rial, valued_position_count, unvalued_position_count, coverage ratio, concentration and sector aggregates; unique (entity_id, as_of_date).
- `workspace_audit_log`: user_id, action, object_type, object_id, request_id, metadata, created_at; append-only.
- `workspace_preferences`: user_id, locale/timezone, default currency, notification quiet hours and compact/expanded view.
All rows containing private workspace state are tenant-scoped. Every select/update/delete must include owner predicate or join through a user-owned parent, and authorization tests must attempt cross-user IDs.

## Valuation and integrity rules

1. A position is valued only when both quantity and a positive price for the same valid as-of date exist.
2. Total value is sum of valid position values; separately report unvalued positions and coverage. Never silently treat unknown as zero.
3. Multiple instrument codes representing one CISIN are counted once in economic total, preserving the source codes as aliases.
4. Historical curve means observed disclosed value, not carried-forward NAV and not a broker account equity curve.
5. Missing disclosure is unknown, never a sale. Delta in disclosure is not proof of an exchange trade.
6. Identity linking uses Ownership's proven links only. Names are display-only.
7. Company valuation is distinct from a shareholder's disclosed stake value; never conflate market capitalization with tracked ownership value.
8. Currency stored as integer Rial; display conversion to Toman happens at presentation only.

## Delivery phases

- Phase 0: architecture, threat model, entitlement and data contracts (this document).
- Phase 1: PostgreSQL schema/migrations, Identity + Commerce clients, auth/entitlement tests.
- Phase 2: watchlists CRUD, mobile-first UI, instrument star, private persistence.
- Phase 3: follow/unfollow resolved investor and company identities, stars on shareholder rows.
- Phase 4: dossiers, observed valuation snapshots, coverage and history.
- Phase 5: relationship graph with evidence, overlap windows and explainability.
- Phase 6: alert rules, deterministic evaluator, Notification integration and inbox.
- Phase 7: rollout, migration/backup, performance, security and release gates.

## Definition of done

- A free user is denied by the API (403), even when calling endpoints directly.
- Missing/invalid session is 401; Identity/Commerce unavailable is 503 (fail closed).
- A user's watchlists, followed identities, notes, rules and events are invisible to every other user.
- Add/remove operations are idempotent; duplicate delivery cannot create duplicate events.
- No writes to Market source SQLite or projection Sidecar.
- Portfolio value output includes date, currency, coverage, valued/unvalued counts and caveats.
- Graph nodes and edges carry evidence/provenance and an inferred/proven distinction.
- Notification preferences, verified contacts and retries are respected.
- Existing public pages and market read contracts remain unchanged.
- Tests cover tenant isolation, entitlement bypass, CSRF, key validation, valuation missingness, graph evidence, alert dedupe, rate limits and service outage behavior.
- CI green; staging load/soak and backup/restore verified before production activation.

## Deliberately deferred

Public/shared watchlists, social following, recommendations, inferred beneficial ownership, direct trade execution, broker synchronization and any claim that disclosure changes are actual transactions.

## Persistence and tenant isolation — implemented

User-created workspace data is stored in the dedicated PostgreSQL database configured by
`WORKSPACE_DATABASE_URL`; it is not stored in browser storage, the market source SQLite
database, or the rebuildable Market Sidecar.

The authenticated Identity service supplies the canonical user UUID. The API does not accept
a client-supplied owner ID. Every workspace row carries `user_id`, API reads and mutations
are scoped to that authenticated UUID, and successful request transactions commit to
PostgreSQL. A user's records remain available after logout, browser changes, and service
restarts because they are database records rather than browser state.

There are three database-level safeguards in addition to the API owner predicates:

1. Composite foreign keys bind watchlist symbols and entity snapshots to their parent rows
   under the same `user_id`.
2. Alert rules must point to a watchlist/entity owned by the same user, and alert events
   must reference a rule owned by that same user.
3. PostgreSQL Row-Level Security is enabled and forced on all user-owned Workspace tables.
   The API sets transaction-local `app.user_id` from the Identity-authenticated UUID.
   The runtime database role is non-superuser and is not the table owner.

Migrations are applied in order by
`python scripts/manage_workspace_migrations.py --apply --grant-role WORKSPACE_APP_DATABASE_ROLE`.
The migration-owner connection and the low-privilege runtime connection must be separate.

## Production activation requirements

The code and PostgreSQL isolation tests are in the repository, but a GitHub Pages deployment
alone cannot run the Workspace API or persist rows. Before real users can save data, deploy
the Workspace container and dedicated PostgreSQL database, apply all Workspace migrations,
and configure the runtime secrets/variables in the production environment.

The main dashboard must send `/api/v1/workspace/*` requests to the actual Market API edge
origin, or be served from an origin whose reverse proxy routes those paths to
`workspace-api:8000`. If the dashboard remains on GitHub Pages, set the
`tloomberg-api-base` meta value in `docs/index.html` to the real HTTPS Market API origin.
Set `tloomberg-auth-api` to the real HTTPS Identity/SaaS origin in both
`docs/index.html` and `docs/saas/index.html`; `same-origin` is only correct when that
same origin actually proxies the respective API. Dashboard API calls include credentials
for cross-origin requests. When the page, Identity API and Market API use sibling
subdomains, configure `IDENTITY_COOKIE_DOMAIN` to their verified parent domain
(for example `.example.com`); Identity validates it against its trusted hosts and applies
the same domain when clearing the session cookie. Also include the actual dashboard origin
in both Identity and Workspace CORS allowlists. Do not use a parent domain that is not
controlled by the application.

The production SaaS Compose stack expects the external Docker network
`tloomberg-market-backend`, created by the Market production stack. Start the Market stack
first, then the SaaS stack. Set `WORKSPACE_TRUSTED_HOSTS` and
`WORKSPACE_ALLOWED_ORIGINS` to the real dashboard/API hosts and HTTPS origins.
Do not enable Pro Workspace for customers until the deployed API, database, migrations,
Identity/Commerce calls, and browser-to-API route have been verified together.

