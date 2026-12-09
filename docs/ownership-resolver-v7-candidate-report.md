# v7 ownership resolver candidate — implementation record

## Branches
- Snapshot overlay base: `snapshot/v7-recorded-2026-11-21`.
- Candidate: `candidate/v7-ownership-resolver-2026-11-22`.
- Review-only draft PR targets the two-file v7 snapshot overlay branch, not `main`.
- PR #1 is intentionally unchanged.

## Provenance and limitations
- Input snapshot: v7 captured 2026-11-21 20:45 from `D:\\tsetmc_site`.
- `server.py` source SHA-256: `3ad3e3386706d06a89c571f9cd2ac5be019c4f8cdc3af362e07ec038ccde992b`.
- HTML source SHA-256: `cf5fcf9d9b9ff13a00cd120d8a723819fb05eda3830151f98c6287d74313f3f1`.
- Live-path hashes have not been re-verified because the tunnel is unavailable.
- The snapshot overlay is **not a full historical repository export**: it was branched from the current GitHub `main` tree and only the two application entry files (`server.py` and `ai_studio_code.html`) were replaced with the recorded v7 files. Other repository files remain from `main` and must not be assumed to match the v7 workstation checkout.
- The snapshot source files were normalized from CRLF to LF for Git storage.
- Candidate package path `current/ai_studio_code.html` was mapped to repository-root `ai_studio_code.html`; that is the HTML path present on the repository.

## Implemented
- `open_sidecar_db` uses `uri=True` for read-only URI attachment compatibility.
- v5 date-scoped ownership resolver and `resolved_*` output fields are ported onto v7.
- v7 source-proven duplicate exclusions (`site_excluded_holder_rows`) are preserved and excluded before resolver grouping.
- Same-date denominator is required; unavailable/invalid denominator does not fall back to raw or stale percentages.
- Out-of-range totals remain review-required; values are not silently clamped.
- Frontend consumes resolved groups and does not merge holders by name.
- `SIDECAR_VERSION` remains 7. `ownership_resolver_schema=resolved-v1-source-exclusions` forces rebuild when absent; failed resolver/enrichment must not leave a successful `last_refresh` marker.

## Validation status reported for this candidate
- `py_compile`: pass.
- Three focused `unittest` checks: pass.
- SQL stage-8 flow on synthetic SQLite fixtures: pass.
- `uri=True` ATTACH smoke test: pass; this is not Windows validation.
- JSX/JavaScript parser diagnostics: zero.
- Full project test suite, Windows validation, full-database performance, live hash verification, canary, and before/after checks for احیا / احیا۳ remain pending.
- Focused tests were run in the candidate preparation environment; they are not added as a standalone test suite in this GitHub PR.

## Deterministic representative-row tie-break (2026-11-22)

A follow-up review found that two members of one canonical holder could have the same best identity tier and the same normalized name while carrying different display fields (for example, shares change, price, or market value). The Python endpoint previously retained whichever row happened to arrive first.

Candidate-only correction:
- Keep identity-tier rank as the primary selection rule.
- Keep `name_key` as the first tie-break, preserving parity with the step-8 SQL naming rule.
- For equal rank and equal `name_key`, use a stable tuple of the remaining display fields so selection is independent of SQL row order.
- Compare numeric display fields numerically with `Decimal`, not lexicographically as strings. Numeric strings are parsed as numbers; `None`, malformed, and non-finite values have explicit deterministic ordering. Text fields distinguish `None` from an empty string.
- This is only a deterministic fallback; it does not establish which conflicting source value is factually correct.
- Expanded `tests/test_v7_representative_tie_break.py`, using an in-memory SQLite fixture only. It verifies forward/reverse input-order parity, multi-digit numeric values (9 vs 10), numeric strings, negative and decimal values, missing/malformed/non-finite numeric values, `None` versus empty text, and unchanged same-date ownership calculation.

The typed-key correction and expanded tests are committed to the candidate branch. Local execution is still required before considering the PR ready. No production database, sidecar, deployment, or live service is required for these tests.

## Operational restrictions
- No merge, rebase, deploy, canary, production DB open/write, or sidecar rebuild has been performed.
- Do not connect this candidate to the production database or Sidecar. A legacy Sidecar requires rebuild due to the resolver schema marker.
- Any rebuild/canary requires a separate impact audit, backup, and explicit approval.

## Additional readiness audit finding (2026-11-22)

A static review found that `require_ready()` originally checked only the legacy `last_refresh` marker. If a rebuild failed before the resolver's own failure guard (for example, during source-exclusion collection), an old marker could survive and permit API handlers to treat a stale/partial sidecar as ready.

Correction committed to this candidate:
- `refresh_summaries()` now deletes both `last_refresh` and `ownership_resolver_schema` before the first rebuild operation.
- `require_ready()` now requires both a completion timestamp and the exact `resolved-v1-source-exclusions` marker.
- Added `tests/test_ownership_resolver_readiness.py` with four regression tests covering valid readiness, legacy/mismatched schema rejection, and early rebuild failure.

Validation state for this additional correction:
- Source and test file are committed to this PR branch.
- The four new tests have **not yet been executed** because the isolated local execution environment was unavailable during this review.
- They must be run with the full project suite by the user in their own local shell before the PR is considered ready.


## Read-only source ownership integrity audit (2026-11-22)

A candidate-only diagnostic was added before making any further ownership-calculation changes:

- `tools/audit_ownership_source.py` opens the raw holdings DB in SQLite read-only mode and enables `PRAGMA query_only=ON`.
- It reports duplicate source keys, conflicting same-date issued-share totals, disagreement between `company_daily` and holdings denominators, dates without a positive denominator, raw share totals above 100% before identity resolution, source/pipeline percentage differences against the same-date denominator, duplicate/multi-target xref keys, and conflicting quantities inside verified/inferred canonical groups.
- The denominator comparison follows the resolver's intended precedence: positive `company_daily.total_company_shares`, otherwise positive holdings `total_company_shares`.
- It writes only an optional JSON report file. It does not write either database, open the site Sidecar, contact TSETMC, run the server, or change the frontend.
- Added synthetic SQLite tests in `tests/test_audit_ownership_source.py` for duplicate keys, raw totals above 100%, canonical quantity conflicts, percentage mismatches, denominator fallback, and read-only behavior.

**Local execution is pending.** Run the commands in `docs/ownership-integrity-audit.md` on the workstation, then share the JSON output. Do not modify the resolver based only on these static findings. The audit's raw totals are diagnostic and do not represent final identity-resolved ownership.

This addition does not change the Sidecar schema/version and does not authorize a Sidecar rebuild, canary, production DB write, deployment, or merge. PR #2 remains Draft.


## Mainline correction — exact over-100% holder-pair reconciliation (2026-12-09)

The mainline resolver now handles the case where the same holder is present
once as an unlinked `ondate_share_id` row and once as a stable `share_id`
row, but neither row has enough cross-date evidence for a persistent xref.

The date-level fallback is deliberately narrow:
- The row must be an unlinked record ID on the on-date side and a self/source ID
  on the stable side; already-ambiguous identities are not overridden.
- Both rows must have exactly the same share count and a nonempty normalized
  registry name, with exactly one candidate on each identity scheme for that amount.
- All unique candidate pairs are considered together. Sub-majority pairs are
  collapsed only when the pre-resolution sum is above issued shares and
  removing one copy of every candidate pair brings the sum to at most issued
  shares. Strict-majority twins retain the existing rule.
- If these conditions are not met, rows stay separate and the over-100% or
  unresolved status remains visible. The result is not clamped and no
  persistent shareholder identity link is created.

The daily Sidecar SQL resolver and the live Ownership endpoint use the same
rule. The readiness marker is now
`resolved-v2-over100-exact-pairs`, which forces a complete Sidecar refresh
before existing projections can be served under the new calculation.
