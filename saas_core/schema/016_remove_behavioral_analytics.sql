-- Phase 1: remove behavioral analytics storage and privileges from SaaS.
-- Historical migrations remain immutable for checksum compatibility.
BEGIN;
DROP TABLE IF EXISTS analytics_events CASCADE;
DROP TABLE IF EXISTS analytics_consent_history CASCADE;
DROP TABLE IF EXISTS analytics_consents CASCADE;
DROP SEQUENCE IF EXISTS analytics_event_order_seq CASCADE;
DELETE FROM role_permissions
WHERE permission_id IN (SELECT id FROM permissions WHERE code LIKE 'analytics.%');
DELETE FROM permissions WHERE code LIKE 'analytics.%';
COMMIT;
