# Pro Workspace

The Pro Workspace is being built as a private application service. Product requirements: [PRODUCT_SPEC.md](PRODUCT_SPEC.md), delivery gates: [ROADMAP.md](ROADMAP.md), security: [THREAT_MODEL.md](../../user_workspace_service/THREAT_MODEL.md), schema: [001_workspace_core.sql](../../user_workspace_service/schema/001_workspace_core.sql).

Initial service code currently covers Identity session introspection, Commerce premium entitlement checks, PostgreSQL-backed watchlist CRUD, follow/unfollow of exact shareholder/company keys, alert rule creation/listing and observed-value history reads. It does not yet evaluate alerts, enqueue Notification messages, compose current dossiers/relationship graphs from Market APIs, or modify the main site navigation/star controls. Do not enable in production until the remaining roadmap phases and release gates have passed.
