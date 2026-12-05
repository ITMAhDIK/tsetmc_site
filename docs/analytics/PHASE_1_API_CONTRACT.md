# Phase 1 API Contract

Legacy v0 and v1 both use POST /analytics/events. Existing authenticated clients can continue sending the old six-event payload without schema_version; the server maps it to v0 and preserves the historical summary response when all events are accepted or duplicates.

New SDK clients send event_schema_version=1 with client_event_id, client_instance_id, client_sequence and client_occurred_at. The request still requires the existing authenticated Identity session and current explicit Analytics consent. Existing optional allowlisted component, role, viewport, scroll, active-time and click-coordinate fields remain supported. Unknown fields, including identity/role/permission claims, are rejected per event. Maximum batch size remains 50; request body limit remains 64 KiB.

Example v1 event:
    {
      "client_event_id": "2d0b1c54-5db5-4db4-bf6e-cb54b3d2e0ad",
      "event_schema_version": 1,
      "client_instance_id": "fb90f8d7-3f21-43a8-b03a-91ec8b8b2fd9",
      "client_sequence": 42,
      "client_occurred_at": "2026-12-05T10:14:32.125Z",
      "event_name": "page_view",
      "page_path": "/market"
    }

HTTP 200 means the batch was evaluated, not that every event was newly inserted. v1 response event_results contains per-event client_event_id and status:
- accepted: newly persisted
- duplicate: same key and canonical payload already exists
- conflict: key reused with changed payload or sequence collision
- rejected: invalid event with a safe fixed reason code

Summary fields: received, inserted, duplicates, conflicts, rejected. HTTP 403 means consent is not current; 429 means rate limit exceeded; 413 remains request-body limit. Identity claims come only from verified Identity introspection. received_at, occurred_at, event_order and timestamp status are server/database-owned.
