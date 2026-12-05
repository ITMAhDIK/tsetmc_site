# Phase 0 — Feature Flag Strategy

All flags default OFF unless stated. A disabled flag fails closed for optional analytics and must not affect login, market navigation or financial calculations.

| Flag | Default | Scope/owner | Dependencies | Failure/rollback |
|---|---|---|---|---|
| analytics_ingestion_enabled | OFF | environment/platform | API, DB, consent | disable SDK and reject optional ingestion |
| analytics_semantic_instrumentation | OFF | release cohort/frontend | v1 schema and semantic IDs | fallback v0 or no capture |
| analytics_journey_timeline | OFF | admin cohort/Analytics | event time, session builder, authz | hide UI; raw remains |
| analytics_loop_detection | OFF | environment/Analytics | journey worker/store | pause worker; preserve queue |
| analytics_friction_detection | OFF | environment/Analytics | approved rules | disable classification |
| analytics_feature_store | OFF | environment/Analytics | definitions and deletion | stop writes; retain watermark |
| analytics_admin_reports | OFF pending review | role/environment/product | aggregate API and suppression | hide UI |
| analytics_user_timeline | OFF | privileged roles/security | MFA, audit, range limits | deny user-level reads |
| analytics_personalization | OFF | explicit user scope/product | approved features | revert baseline UI |
| analytics_recommendations | OFF | user scope/product | personalization policy | no recommendation |
| analytics_experiments | OFF | cohort/product+privacy | assignment/audit/consent | stop assignment |

Only authorized release operators change environment flags. User-level flags cannot override consent. Dependencies are validated at startup. Flag changes are audited with actor, environment, old/new value and reason. Rollback is a flag change, not destructive schema rollback. Flags are independently controlled. Current repository does not establish a unified runtime feature-flag service; this is governance design, not implemented config.
