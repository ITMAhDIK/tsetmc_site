# Phase 0 — Canonical Event Contract

## Compatibility

Current API accepts client_event_id, event_name, page_path, component_id, element_role, viewport dimensions, scroll depth, active duration and click coordinates. Current SDK emits six event types and has no browser timestamp or sequence. The contract below is target v1, not implemented in Phase 0. Existing v0 payloads remain accepted during a versioned compatibility window.

## Field specification

| Field | Type / required | Producer and validation | Missing behavior |
|---|---|---|---|
| event_id | UUID, server | server-generated canonical ID | server creates |
| client_event_id | UUID, required | SDK; stable across retries | reject |
| client_instance_id | UUID, v1 required | SDK random per tab/runtime; not fingerprint | null for legacy v0 |
| client_sequence | int64, v1 required | SDK monotonic per instance; gaps allowed | null for legacy |
| client_occurred_at | RFC3339, v1 required | browser claim; skew-validated | legacy marked estimated |
| received_at | timestamptz, server | immutable receive time | server always assigns |
| event_order | int64, server | DB insertion sequence; tie-break only | DB always assigns |
| event_name | enum, required | closed taxonomy | reject unknown |
| event_schema_version | integer, required | supported version | legacy mapped to v0 |
| user_id | UUID, server | Identity-verified; linkable pseudonymous data | reject unauthenticated |
| session_id | UUID, server | Identity auth session, not behavioral session | never client-supplied |
| analytics_session_id | UUID, derived | Analytics session builder | worker assigns |
| navigation_id | UUID, optional | SDK/router logical navigation | null for legacy |
| interaction_id | UUID, optional | SDK correlates action/outcome | null when unrelated |
| page_key/tab_key/panel_key | semantic string <=80 | developer-authored allowlist | null when not applicable |
| target_id | semantic string <=80 | developer-authored control ID | null for non-interaction |
| scroll_container_id | semantic string <=80 | page/panel container ID | null for non-scroll |
| viewport_width/height | int, optional | SDK, 1..10000 | null |
| scroll_depth_pct | number, optional | 0..100; scroll events only | null |
| active_duration_ms | int, optional | 0..180000; active_time only | null |
| metadata | object, optional | event-specific allowlist, proposed max 4 KiB | empty object |

Metadata 4 KiB is a proposed contract cap requiring payload benchmark and privacy review; it is not the existing HTTP cap.

## Time semantics and ordering

client_occurred_at is the claimed browser occurrence time; preserve it and its validation status. received_at is server receive time. event_order is DB insertion order. client_sequence is monotonic only within one client instance. Preferred ordering is validated client time then sequence within an instance; use receive time and event_order for ties/diagnostics. Cross-tab ordering is best-effort.

Provisional clock-skew policy: ±5 minutes from receive time. Outside this window preserve the claimed timestamp but mark clock_skew_suspect and do not use it as trusted chronology; fall back to receive time/event_order. This numeric threshold is NEEDS_REVIEW and must be calibrated against observed browser clocks before Phase 1. Never rewrite client time with server time.

Delayed batches retain original client time/sequence. Missing sequence numbers are gaps, not proof of data loss. Equal timestamps use sequence only within an instance. Browser clocks are not trusted as sole truth.

## Idempotency

Canonical key: (authenticated user_id, client_event_id). Server event_id is distinct. Same key/same canonical payload is acknowledged as duplicate. Same key/different payload is a conflict (target 409 or per-item conflict), never overwrite. Current unique index + ON CONFLICT DO NOTHING does not explicitly detect changed-payload conflict; Phase 1 must close this.

## Metadata and privacy

Metadata is a strict per-event allowlist with schema/version and size/depth limits. Reject unknown keys, arbitrary nested objects, free text, URLs, emails, phone numbers, DOM nodes, selectors, textContent, href, form values, clipboard, credentials, payment/bank details, IP and user-agent fingerprinting. Never accept caller-supplied user_id, session_id, roles or permissions.

## Valid request example

```json
{
 "client_event_id":"2d0b1c54-5db5-4db4-bf6e-cb54b3d2e0ad",
 "client_instance_id":"fb90f8d7-3f21-43a8-b03a-91ec8b8b2fd9",
 "client_sequence":42,
 "client_occurred_at":"2026-12-05T10:14:32.125Z",
 "event_name":"tab_change",
 "event_schema_version":1,
 "navigation_id":"6f642e6d-90fd-4214-9f4f-4bbbf15bcb4c",
 "interaction_id":"c0bdb92a-32a2-4c54-990b-ef4cb3e2ef8e",
 "page_key":"investor_network",
 "tab_key":"relationships",
 "panel_key":null,
 "target_id":"tab_relationships",
 "scroll_container_id":null,
 "metadata":{"source":"user_action"}
}
```

Server event_id, received_at, event_order, user_id and Identity session_id are absent from browser input.

## Invalid examples

- unknown event such as purchase before taxonomy support;
- negative sequence, malformed UUID or unsupported schema version;
- full URL, query string or fragment;
- metadata containing typed_text/password or unknown keys;
- only one coordinate of an x/y pair;
- scroll_depth_pct on page_view;
- client-supplied user/session/role;
- same client_event_id reused with a different payload.

## Compatibility

Keep current six event names and v0 route during transition. Map legacy events to schema v0 and mark missing client time/sequence as unavailable; never fabricate them from server insertion order. Add v1 through a versioned contract and deprecate v0 only after metrics and human approval.
