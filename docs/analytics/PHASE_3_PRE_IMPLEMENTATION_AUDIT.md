# Phase 3 — Pre-Implementation Audit

## Execution boundary

- Repository: `ITMAhDIK/tsetmc_site`
- Target branch: `database-optimizer`
- Starting HEAD: `829a65d93f779822dbaf6de012b4a2b9c9fa6d01`
- Default branch observed separately: `main` at `0ac5eda9ae46b17af239ad4466692a1516779729`
- No branch was created, checked out, or modified by this audit.

## Existing architecture

The Analytics service is an independent FastAPI service backed by its own PostgreSQL database. The API obtains the caller through `analytics_service.identity.current_user`, which introspects the supplied session through the private Identity `/internal/introspect` API. Analytics does not query Identity tables. The current principal contains a verified user UUID and Identity session UUID.

The event ingestion route is `POST /analytics/events`, implemented in `analytics_service/event_time_api.py`. It validates and persists batches through `analytics_service.ingestion.record_event_batch`. The insertion path is transactional, consent-gated, per-user idempotent, and logs aggregate diagnostics. It currently performs no timeline reconstruction and does not enqueue a reconstruction job.

The only Analytics worker found is `analytics_service/retention_worker.py`; it performs scheduled raw-event retention deletion under an advisory lock. No durable Analytics reconstruction queue, timeline projection, session builder, or checkpoint implementation exists at the starting commit.

## Existing schema

Migrations 001–003 are present and are append-only under the migration manager's checksum validation.

- 001 creates consent state/history, raw `analytics_events`, ingestion limits, audit logs and indexes.
- 002 adds nullable client instance, client sequence and original client time; it adds schema version, timestamp validation state and canonical payload hash.
- 003 adds semantic page/tab/panel/target/container IDs plus navigation and interaction UUIDs, extends the event-name allowlist, and bounds metadata.

There is no Analytics Session table, Client Instance table, Navigation projection, Interaction projection, Timeline entry table, reconstruction job/outbox, or checkpoint table.

**Important ownership distinction:** `analytics_events.session_id` stores the Identity session UUID supplied by the verified server principal. It is not an Analytics behavioral session ID. Phase 3 must preserve this as an authentication boundary and add an Analytics-owned session identity rather than relabeling or overwriting the existing column.

Raw events are not protected by an immutability trigger. Application code appends events and supports consent withdrawal/retention deletion. Derived projections must therefore remain rebuildable and must be removed when their source events are erased; they must never resurrect deleted events.

## Event compatibility and producer coverage

Phase 1 v1 event fields include client_event_id, client_instance_id, client_sequence and client_occurred_at. The server owns received_at and event_order. occurred_at is effective analytical time: trusted client time when accepted by the configurable clock-skew policy, otherwise server receive time. The default ±300-second threshold is explicitly provisional. v0 rows have NULL client time, instance and sequence and are marked `legacy_unavailable`; no synthetic sequence or client instance may be introduced.

Phase 2 adds semantic event types: tab_view, tab_change, panel_view, filter_apply, sort_change, search_submit, export_start, export_complete, error_view, empty_state_view, loading_timeout and form_validation_error. rage_click and dead_click are derived-only and rejected as raw browser events. Semantic IDs are checked against `analytics_service.semantic_registry`; metadata is flat, event-specific and allow-listed.

The Phase 2 acceptance report records 634 passed and 5 skipped in automated CI, but explicitly says real-browser tests and actual UI performance were not run. Portfolio, Investor History, Watchlist, Account and Admin have route lifecycle instrumentation only; loading_timeout and form_validation_error are deferred; several detailed controls are not instrumented. Consequently Phase 3 must represent missing producer coverage and unresolved outcomes as incomplete, never synthesize events or causal links.

## Chronology constraints

Within a trusted client instance, event time is ordered using effective occurred_at and client_sequence as specified by Phase 1. Sequence gaps are valid and must remain visible. For clock-skew-suspect and legacy events, effective occurred_at already falls back to received_at; original client_occurred_at remains available for diagnostics. client_sequence is not comparable across instances. Cross-instance ordering can only be best-effort, with received_at and event_order as server evidence.

The existing raw event `session_id` is the only authoritative logout/re-login boundary currently available in the event stream. No Analytics logout event exists in the Phase 2 taxonomy. Phase 0's 30-minute inactivity proposal is marked NEEDS_REVIEW. Therefore the default reconstruction must not silently apply 30 minutes as a validated product rule or fabricate session end timestamps. A configurable, explicitly versioned inactivity policy may be enabled operationally; when it is absent, session end remains unknown.

## Privacy, consent and authorization

Consent defaults to denied and is checked in the ingestion transaction. Withdrawal in `update_consent` deletes the user's raw events and ingestion-limit rows. Derived-data deletion and replay protection must be transactionally tied to that lifecycle. Timeline responses must never include raw metadata or page_path, and must use fixed descriptions from semantic event codes.

Existing individual event-history authorization is in `analytics_service.api._require`: `analytics.users.read`, superadmin role, enabled MFA and verification within 15 minutes. Individual timeline inspection must reuse this gate and audit each access. A self-service timeline must derive user_id exclusively from the Identity principal. Session IDs supplied in URLs must always be scoped to that user.

## Risks and implementation decisions

1. **No queue exists:** add a durable Analytics-owned job/outbox row in the same transaction as successful raw event insertion. The API only enqueues; a separate worker claims jobs asynchronously.
2. **No approved inactivity rule:** default to one provisional Analytics session per verified Identity session, with an unknown end. Do not equate the two IDs. Optional timeout behavior must be explicit, configurable and policy-versioned.
3. **No navigation source signal for all events:** retain `navigation_source=unknown` unless an allow-listed producer signal exists. Do not infer human initiation from route changes.
4. **No outcome for several event types:** preserve interactions as incomplete when no explicit correlated result exists.
5. **Legacy events lack v1 context:** retain them with `legacy_unavailable` chronology and no invented client/navigation/interaction IDs.
6. **Bounded processing:** rebuild a single affected Identity-session slice, cap the loaded event count, use keyset/ordered queries and persist job/checkpoint state. If the slice exceeds the configured bound, fail visibly rather than load unbounded user history.
7. **Retention/withdrawal:** delete projections and queued jobs with raw event deletion; use source-event references and database constraints where compatible with current fixtures and deletion semantics.
8. **No individual timeline UI:** Phase 3 can expose a protected API; no public GitHub Pages timeline view should be created.

## Audit conclusion

The existing Phase 1/2 event stream is sufficient for a conservative, best-effort timeline projection with explicit uncertainty. It is not sufficient for complete human-intent reconstruction across all pages, reliable session inactivity boundaries, or universal action outcomes. Phase 3 implementation must keep these limitations visible and must not expand into loop detection, friction scoring, behavioral feature engineering, or dashboard redesign.
