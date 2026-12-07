-- Identity no longer grants permissions for behavioral analytics collection.
-- Keep the initial schema immutable; this migration removes obsolete RBAC entries.
BEGIN;
DELETE FROM role_permissions
WHERE permission_id IN (SELECT id FROM permissions WHERE code LIKE 'analytics.%');
DELETE FROM permissions WHERE code LIKE 'analytics.%';
COMMIT;
