-- Allow only the Super Admin role to create and inspect encrypted off-host backups.
BEGIN;

INSERT INTO permissions(code, description)
VALUES ('backups.manage', 'Create and inspect encrypted off-host SaaS backups')
ON CONFLICT (code) DO NOTHING;

INSERT INTO role_permissions(role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code = 'backups.manage'
WHERE r.code = 'superadmin'
ON CONFLICT DO NOTHING;

COMMIT;
