# Phase 2 Test Report

At implementation commit time CI has not yet executed this revision. Every outcome below is NOT RUN until the corresponding GitHub Actions run completes.

## Tests added
- SDK: stable stock route path, tab/search correlation IDs, no query capture, nested scroll attribution and milestone deduplication.
- Backend unit: event allowlist, derived-event rejection, identifier registry, event-specific required fields, metadata allowlist, search interaction ID and legacy v1 compatibility.
- PostgreSQL: semantic tab-change persistence and duplicate retry.
- API/PostgreSQL: semantic event acceptance/persistence and rejection of unexpected private metadata.
- Existing Phase 1 tests remain in the CI matrix.

| Test group | Initial status |
|---|---|
| Node syntax check | NOT RUN |
| Browser SDK/SaaS Node tests | NOT RUN |
| Analytics unit tests | NOT RUN |
| Real PostgreSQL integration | NOT RUN |
| Fresh migration 003 and legacy-row migration checks | NOT RUN |
| Full repository suite | NOT RUN |
| Real-browser route/tab/nested-scroll tests | BLOCKED — no browser runner found |
| Actual frontend interaction performance | NOT RUN |
| Production-scale/soak benchmark | NOT RUN |

Node tests use a fake window, not a real browser. PostgreSQL integration is considered passed only if CI runs against the dedicated disposable Analytics database. No production capacity claim is made.
