# Sector Index Phase 2 — Historical Membership & Corporate Actions

## Scope and evidence boundary

Phase 2 adds an auditable management layer to the Phase 1 calculation engine. It does not run a historical backfill, connect to production databases, modify the Market Data schema, or infer history from current classification.

The source audit established these actual contracts:

- \`data/instrument_sectors.json\` is a current instrument identity snapshot containing \`ins_code\`, \`cSecVal\`, \`lSecVal\`, sub-sector fields, and symbol. Its generated timestamp is 2026-11-24; it does not contain effective-dated group history.
- The selected fixture's \`instrument_classification.xlsx\` exposes current eligible classification records with \`ins_code\` and \`cgrValCot\`; it does not establish membership entry/exit dates.
- Market Data owns a read-only view over the existing holdings database. \`companies.total_shares_current\` is a current share count; \`trading_days\` provides daily prices/volume. The Market Data API does not expose corporate actions, historical sector membership, or suspension state.
- Phase 0 audits raw \`corporate_actions.action_type\` and \`verification_status\` labels, but does not validate their financial meaning. It also explicitly warns that \`holdings_history.price\` is a valuation price, not independently certified exchange close, and dated share counts are not proven complete.
- No validated Codal dividend ledger, rights entitlement valuation, effective-dated group history, or historical suspension feed was found in the inspected service contracts.

Therefore no current sector snapshot is expanded backwards. No source action label is mapped to a financial event unless a normalized event with required fields, confidence, and source reference is explicitly supplied.

## Historical membership

New \`sector_index_constituents\` records are keyed by index series, \`ins_code\`, and \`valid_from\`. Each record retains sector code, optional initial weight, adjustment factor, source reference, and confidence. Entry date is inclusive and exit date is exclusive:

\`valid_from <= day < valid_to\`

A closed interval also records the source and confidence for the exit date. Exact duplicate ingestion is idempotent; a conflicting duplicate or overlapping interval across sector groups for the same index family is rejected. The database indexes index/date, instrument/date, and sector/date lookups.

\`change_group\` closes the prior group's interval and opens the new group's interval for all four index families in one transaction. Historical rows are retained. If the effective date is unknown, \`record_unresolved\` records an issue without creating a membership interval. Inferred/incomplete memberships can be inspected but are excluded from Phase 1 calculation inputs.

The existing Phase 1 \`index_constituents\` table and its methods remain for compatibility; the new table is separate and does not create an instrument registry.

## Corporate-action lifecycle and provenance

The normalized event store records source ID/reference, instrument ID, event type, announcement/effective/ex/record dates, adjustment factor, cash amount, rights value, old/new shares, reference/subscription prices, successor ID, lifecycle status, confidence, payload, and revision.

Lifecycle states: \`detected\`, \`validated\`, \`scheduled\`, \`applied\`, \`rejected\`, \`incomplete\`, \`superseded\`, \`cancelled\`. State transitions are explicit and audited. Raw/detected or inferred events are not calculation inputs. Deterministic event IDs can be derived from source identity. Duplicate source identity with conflicting payload is rejected.

A correction appends old/new payloads and a reason, increments the revision, identifies affected sectors over the old/new effective-date interval, marks dependent index rows \`stale\`, and creates a pending rebuild request from the earliest affected date. Cancelling or superseding an already-applied event creates a new revision and a rebuild request. No rebuild executes automatically.

## Supported normalization matrix

| Event | Required evidence | Phase 1 representation / treatment |
|---|---|---|
| Cash dividend | Ex-date, positive cash per eligible pre-event share, verified/source-confirmed status and provenance | Cash dividend; excluded from price return and added to total return under the Phase 1 gross reinvestment convention |
| Retained-earnings capital increase | Effective date and verified old/new total shares with new > old | Stock dividend ratio = new total shares / old total shares; split-unit adjustment in price and TR |
| Forward split | Effective date and verified factor > 1 | Stock split; share-unit neutralization |
| Reverse split | Effective date and verified factor in (0,1) | Stock split representation with reverse ratio; share-unit neutralization |
| Cash capital increase | Effective date, old/new shares, subscription price, reference price, and verified rights fair value per pre-event share | Rights issue; entitlement value included in price and total return to avoid an ex-rights artificial loss |
| Rights issue | Same complete entitlement fields and provenance | Rights issue; no zero-value fallback |
| Issued-share change | Effective date and old/new share observations | Generic share change; divisor/dated-share path for price index only; rejected for TR absent a verified entitlement |
| Suspension / resumption | Effective date and source provenance | Trading-status gate; a suspended instrument blocks calculation when no fresh price exists; no stale-price substitution |
| Constituent addition/removal | Explicit effective date and source | Managed through effective-dated membership, not translated to a price event |

Rights-value convention: \`rights_value\` is the verified net fair value of the entitlement per pre-event share, after considering the subscription payment. The Phase 1 return component adds this entitlement to post-event market value. Subscription/reference prices are required as a validation gate and retained in the event audit record; the normalizer does not derive rights value from them.

## Unsupported / incomplete

- Cash dividends without an ex-date or amount: incomplete; announcement date is never substituted for ex-date.
- Retained earnings increases without verified old/new shares: incomplete.
- Cash capital increases or rights issues without subscription price, reference price, share entitlement, or rights value: incomplete; no zero-value assumption.
- Share-count changes with unknown cause: only generic price-index share-change treatment; no TR entitlement is inferred.
- Merger/successor mapping, special distributions, unknown event types: unsupported pending source contracts and methodology.
- Current classification snapshots without effective dates: unresolved membership, not historical membership.
- Suspension status without an explicit status event: unknown; the engine does not infer a suspension merely from a missing observation.

## Divisor and return integration

Phase 1's market-cap divisor and return formula remain the single calculation implementation. The Phase 2 normalizer emits existing \`CorporateAction\` values only for supported event types. A verified rights issue now carries a separate \`rights_value_per_share\` term. Phase 1 constituent return adds rights value to both price and total-return wealth; cash dividends remain total-return-only; split/bonus ratios adjust share units. Generic issued-share changes remain prohibited in TR calculations.

The service layer retrieves effective-dated Phase 1 constituent intervals and normalized actions; SQL remains outside the mathematical engine. It also exposes a suspension calculation gate and quality reports.

## Data quality and audit

Membership quality reports include unresolved issues, low-confidence records, overlapping periods, and closed intervals missing exit provenance. Event quality reports include lifecycle/confidence counts, missing effective/ex dates and dividend amounts, source-payload conflicts, unsupported types, revision/audit counts, and pending rebuild requests.

## Tests and benchmarks

Run:
\`\`\`bash
PYTHONPATH=. python -m pytest -q tests/sector_index_service/test_phase2_management.py
PYTHONPATH=. python -m pytest -q tests/sector_index_service/test_sector_index_calculator.py tests/sector_index_service/test_repositories_api.py
PYTHONPATH=. python tools/benchmark_sector_index_phase2.py --output output/sector_index_phase2_benchmark.json
\`\`\`

GitHub Actions benchmarks 1,000 / 10,000 / 100,000 membership rows and 10,000 event records, including membership reconstruction, duplicate detection, event lookup, normalization, elapsed time, and peak traced memory. Benchmarks use temporary SQLite databases and synthetic records only.

## Phase boundary

No automatic import of current group classifications, no production source adapter, no historical backfill, no scheduled processing, no frontend/public API change, no production DB write, no merge, and no deployment. Phase 3 is not started.
