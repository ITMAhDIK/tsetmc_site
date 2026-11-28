# Authentication and Identity Service setup

## Source of truth

Identity Service is the only owner of user accounts, credentials, email/phone verification, sessions, MFA, roles, permissions, user status, legal acceptance and identity audit events.

The SaaS API is a browser-facing BFF/composition layer. It must not store a second set of account credentials or write Identity roles, session state, MFA secrets or OTP challenges. Historical tables in the old SaaS schema remain read-only during cutover; new account operations are performed by Identity.

## Browser endpoints

The Identity API currently exposes these account routes:

- POST /auth/register — email/password registration.
- POST /auth/login — password login.
- POST /auth/phone/request and POST /auth/phone/verify — phone OTP challenge and verification.
- GET /auth/me — current account/session profile.
- POST /auth/logout — revoke the current session.
- GET /auth/mfa/status, POST /auth/mfa/setup, POST /auth/mfa/confirm, POST /auth/mfa/verify — privileged MFA setup and session verification.

Use the configured same-origin browser route/Gateway in production. Do not point a public browser directly at a private service hostname or expose Identity's internal service token. Do not store Identity service credentials in JavaScript, HTML, local storage or a public config file.

## Independent database and runtime configuration

Identity owns its own PostgreSQL database, migration history, migration role and runtime role. The Identity API and Identity SMS worker use only the Identity runtime DSN. Commerce, CRM, Analytics, Notification and the SaaS BFF use separate database credentials and must not share the Identity database password.

Production configuration is supplied through the protected secret manager, not committed to Git:

- IDENTITY_DATABASE_URL — Identity runtime connection string.
- IDENTITY_MIGRATION_DATABASE_URL — one-shot migration-owner connection.
- IDENTITY_EXPECTED_DATABASE_NAME — explicit database name guard.
- IDENTITY_OTP_HMAC_SECRET — independent high-entropy OTP digest key.
- IDENTITY_OUTBOX_FERNET_KEY — encryption key for the Identity notification outbox.
- IDENTITY_ADMIN_MFA_FERNET_KEY — encryption key for administrator MFA seeds.
- Identity private service credentials, bootstrap administrator phone and SMS provider credentials — each must be scoped to its intended service/worker and rotated independently.

Remote PostgreSQL connections must use certificate-verified TLS (sslmode=verify-full) and the approved CA chain. Use distinct migration, runtime and backup roles. The runtime role must not own the schema or have permission to create/alter tables.

## OTP delivery

The OTP challenge and encrypted delivery outbox belong to Identity. The independent identity-sms-worker reads only Identity's database/outbox, decrypts the destination in memory, dispatches through the configured provider adapter and records bounded delivery/retry state.

A CI fake sender verifies application behavior only. A production release still requires an approved sender/account, real provider credentials, sandbox/callback evidence and controlled delivery verification to a test handset. Never log OTPs, phone numbers in clear text, provider secrets or raw session tokens.

## Super Admin and MFA

Super Admin account listing/detail, status changes, role changes, MFA and Identity audit remain Identity-owned. The SaaS admin page forwards those operations through authenticated private contracts. Private routes require the Identity service credential, a valid acting-user session, the Super Admin console permission, an action-specific permission and recent session-bound MFA verification.

The current privileged-session MFA window is 15 minutes. TOTP replay is rejected by Identity. Only roles explicitly marked manageable in the Identity role catalogue may be changed through the UI; the Super Admin role is not assignable through the ordinary role editor.

## Local testing

Run the Identity service tests from its service package using its own test configuration and PostgreSQL test database, then run the SaaS BFF/architecture tests. The repository CI also runs the broader CRM, Commerce, Analytics, Notification and SaaS test suites independently.

Do not treat a mock service response, local SQLite fixture or passing unit test as proof of production DNS, TLS, SMS provider delivery, payment provider onboarding or bank settlement.
