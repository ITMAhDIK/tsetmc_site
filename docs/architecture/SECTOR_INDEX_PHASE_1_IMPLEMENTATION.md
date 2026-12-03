# Phase 1 implementation report — Sector Index Engine (methodology v1.2)

## Gate and scope

Phase 0 passed on the selected 147-workbook repository sample in GitHub Actions. Its audit confirms usable aligned price/share observations for 114 classified sample instruments, but does not validate official close semantics, daily share completeness, historical sector membership, or a dividend ledger. Phase 1 therefore implements the pure engine and validates its price path on the real sample; total-return paths are exercised with synthetic, explicitly validated dividend coverage and are rejected for the real sample.

## Methodology

- Four distinct series share a base date/value of 1000.
- Price capitalization index: previous market-cap weights determine the market-return-only target level; divisor is set to current aggregate capitalization / target level. This preserves continuity across share-count and membership changes.
- Equal-weight price: previous-close weights drive the session return; weights drift by constituent price return and rebalance after close monthly by default, optionally quarterly.
- Verified rights issues with a separately sourced net rights value per pre-event share are included in price and total-return wealth; cash dividends remain total-return-only. Total-return variants use separate constituent total returns: split-adjusted close plus verified cash distribution per pre-event share, reinvested at ex-date close. Tax is gross/zero by default unless explicit coverage specifies a tax rate.
- Membership effective intervals use exclusive valid_to dates. Removal-date observations are required to calculate the final included return. Membership changes trigger post-close reweighting.
- Decimal precision 34 for internal calculation; output/database values are rounded only by conversion to SQLite REAL at persistence boundary.
- SHA-256 input fingerprint includes ordered observations, membership, actions, coverage and algorithm version.

## Data readiness and limitations

- Selected workbook \`holdings_history.price\` is used only as a valuation-price test input; it is not claimed to be an independently verified official exchange close.
- \`company_history.total_company_shares\` observations are used only where same-date data exists; no missing-date fill is performed.
- Real selected test-data supports price-index smoke testing. It does not support a validated total-return series; the calculator requires complete, validated, source-referenced coverage over the whole requested interval.
- Corporate-action source labels are not auto-mapped. Cash dividends, splits and stock dividends require normalized verified action models. Generic share changes only affect divisor through dated shares. Rights issues and cash capital increases require verified subscription/reference prices and net rights value; otherwise they remain incomplete. Mergers, special distributions and unknown/unverified events are rejected.
- Suspension state is not independently represented by the selected workbook data. A missing active constituent observation fails the calculation rather than being converted to zero return or stale price.
- Historical sector membership is accepted only as effective-dated input; the current classification snapshot is not promoted to historical membership.

## Test and benchmark evidence

GitHub Actions runs the synthetic mathematical suite, repository/API tests, Phase 0 tests, a read-only real-workbook price-index smoke test, and the 10/100/500/1,000/3,000 constituent benchmark. CI results and the benchmark JSON are attached to the workflow run. No production data is read or written.

## Phase boundary

No production backfill, scheduler activation, external source adapter, frontend work, production deployment, or merge is part of this phase. Phase 2 must supply validated daily market-close data, effective-dated shares/membership, verified corporate-action normalization, and a production incremental-state design.
