# Phase 2 Privacy Review

## Controls retained
- Explicit opt-in and authenticated Identity session remain prerequisites; capture disabled by default.
- Consent withdrawal continues to disable collectors and clear the memory queue.
- Identity claims remain server-owned; Identity and Analytics databases remain independent.
- Phase 1 event IDs, sequence, occurrence timestamps, retries, acknowledgements and queue bounds are retained.
- No guest tracking or browser fingerprinting is added.

## Data exclusion controls
| Data | Control |
|---|---|
| visible labels, innerText, textContent, DOM serialization | semantic IDs are hard-coded; no content-reading API added |
| href/full URL/query/fragment | only registered data-analytics-target is read; stock path is static /stock |
| search terms/input values | Enter emits target and interaction ID only; query value is never read |
| form fields/clipboard | no serialization, keylogging or clipboard access |
| filenames/export contents | only target, interaction ID, export type and outcome |
| private record/user IDs, phone/email | registry excludes personal identifiers; no caller identity fields |
| raw exceptions/stack/request/response bodies | fixed error target and allowlisted reason code |
| raw scroll/mouse stream | vertical milestones only, container-relative, deduplicated |

## Metadata
Only source, result, reason_code, count, filter_code, sort_code, direction and export_type; flat scalar values, 12 properties maximum and 4 KiB maximum. Unknown keys, nested objects and invalid codes are rejected.

## Residual limitations
- Generic legacy click collector remains and records component/role, event type and bounded viewport-relative coordinates only; it does not read labels or href.
- Historical page paths are not rewritten; new SDK stock paths no longer include ticker.
- Both Stock Detail event popovers use explicit semantic scroll-container IDs; scroll milestone state resets when the corresponding day key changes or the popover is reopened.
- Real-browser privacy inspection was not run because no browser runner exists in inspected CI.
- Portfolio, Watchlist, Account and Admin have page lifecycle coverage only.
- Actual semantic metadata is small fixed-code content; 4 KiB is a hard server cap.

Conclusion: no new sensitive data category is intentionally collected; semantic tracking remains opt-in and content-blind.
