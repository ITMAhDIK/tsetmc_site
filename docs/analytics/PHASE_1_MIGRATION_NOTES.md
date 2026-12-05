# Phase 1 Migration Notes

Migration 002_event_time_ingestion.sql is additive and forward-only; migration 001 is immutable.

Adds nullable client_instance_id, client_sequence and client_occurred_at; event_schema_version default 0; timestamp_validation_status default legacy_unavailable; optional canonical payload hash/version; non-negative/version/status/hash constraints; unique per-user instance-sequence index; and a user/instance/time reconstruction index. received_at and event_order already exist and are preserved.

Existing rows are not backfilled with client time or sequence. Their event_schema_version is 0 and timestamp_validation_status is legacy_unavailable. Existing occurred_at remains unchanged. No table recreation or historical event deletion occurs.

Apply with the existing migration owner after backup and expected-database verification:
    python scripts/manage_analytics_migrations.py --apply
    python scripts/manage_analytics_migrations.py --check

The CI workflow creates a second disposable database containing only migration 001 plus a pre-existing legacy event, then applies migration 002 and verifies the row is preserved with client time/instance/sequence NULL and legacy_unavailable status. The runner uses a transaction and checksum ledger. Recovery is forward-fix or restore from a verified backup; no destructive down migration is provided.
