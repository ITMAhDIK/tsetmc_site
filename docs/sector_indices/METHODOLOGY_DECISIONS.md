# Sector Index Methodology Decision Register

**Status date:** 2026-12-09  
**Rule:** an unapproved or unsupported methodology must remain visibly provisional/blocked. A calculator default is not owner approval.

## Decision register

| ID | Decision | Current implementation / source evidence | Recommended treatment | Approval | Current status |
|---|---|---|---|---|---|
| M-01 | Capitalization share basis | IndexDefinition supports total_shares and free_float; engine defaults to total_shares. Provider exports directly observed dated issued shares separately from sampled/current values. No proven historical free-float series. | Keep total-issued-share capitalization as a distinct methodology. Do not call it free-float adjusted. Create a separate identifier only if reliable dated float inputs become available. | Owner approval of publication methodology | **Provisional** |
| M-02 | Equal-weight rebalance | Engine defaults to monthly. Project charter prefers monthly; quarterly is also represented in the model. | Preserve monthly rebalance. Do not use daily equal weighting. Record each rebalance's applied previous-period weights. | Confirm monthly convention for published series | **Provisional; monthly default retained** |
| M-03 | Price field | Source export uses raw unadjusted official close p_closing. Adjusted-price observations are exported separately. | Use raw close only with separately verified economic events and divisor continuity; never apply the same adjustment twice. | Verify official field/unit and event rule | **Blocked on source evidence** |
| M-04 | Price unit and currency | Export explicitly declares source unit/currency unverified; model/backfill no longer assumes IRR. | Keep currency UNVERIFIED. Verify TSETMC price unit and any Rial/Toman conversion from authoritative source documentation before labelling/displaying units. | Owner/source verification | **Blocked** |
| M-05 | Capital increase, bonus and split | Phase 2 event model can represent action types and share multipliers. Raw provider evidence is not automatically a verified event. | Require documented old/new shares, effective date, ratio and source evidence. Test the divisor/price continuity for each event class separately. | Approve event taxonomy and source evidence | **Partially implemented; data blocked** |
| M-06 | Rights issue | A share-count change does not prove a rights issue or its economic treatment. | Require rights ratio, subscription price/value, effective date and authoritative source. Fail closed if economics are ambiguous. | Owner approval after source evidence | **Blocked** |
| M-07 | Cash dividend | Dividend notices are distinct from cash-dividend events. Generic date/event_date is not an Ex-date. Total Return now requires an explicit complete-history certification and verified dividend evidence. | Never infer Ex-date. Store DPS, ex-date, currency, gross/net, meeting approval, payment date, source URL and verification evidence. | Owner approval of data source and dividend convention | **Blocked** |
| M-08 | Total Return convention | Engine supports separate Total Return series; no production-approved reinvestment convention is evidenced. | Candidate: gross total return, cash dividends reinvested on the verified Ex-date, no tax withholding unless the official methodology says otherwise. Compare alternative net-return convention before approval. | **Required** | **Blocked / not approved** |
| M-09 | IPO / new constituent admission | Engine has membership intervals and first-observation behavior, but official admission/divisor data is not proven complete. | Add only on authoritative effective membership date. If a divisor-neutral admission is required, calculate with verified close and shares at the effective session. Do not backdate to first price if membership date is unknown. | Owner approval and authoritative feed | **Blocked for verified history** |
| M-10 | Delisting / removal | Membership intervals can end, but removal value/compensation events require evidence. | Remove on verified effective date with approved treatment for final price, cash-out, liquidation or unresolved recovery. No silent disappearance. | Owner approval | **Blocked for verified history** |
| M-11 | Group transfer | Current cSecVal/lSecVal is only current snapshot. No historical effective dates are proven. | Store non-overlapping effective-dated intervals. Use exchange-session effective-date semantics; retain announcement/source timestamp separately. Never backfill today's group over all history. | Owner approval of effective-date interpretation | **Blocked** |
| M-12 | Stale price threshold | Engine rejects stale/missing observations; source readiness report can report coverage. No evidence-backed maximum age is approved. | First measure by instrument/group/date and distinguish no-trade, suspension and collection gap. Set a threshold only after evidence and policy approval. | Required before production | **Not set intentionally** |
| M-13 | Suspensions and no-trade sessions | Missing observations are not automatically zero returns or suspensions. | Retain an explicit session/instrument state from authoritative trading/calendar data. Do not forward-fill as a normal close or manufacture zero return. | Approve after data-source review | **Blocked where state unavailable** |
| M-14 | Trading calendar | Provider trading_days stores dated instrument rows; it does not on its own explain every missing row. | Define a canonical TSE/IFB session calendar and preserve per-instrument state within a session. Do not use calendar weekdays alone. | Owner/source validation | **Partial** |
| M-15 | Different start dates | Engine uses a base level of 1000. Historical group/series coverage may differ. | Record base date for every group and series. Common base date only where all required members/data are supported; otherwise disclose later start date, never fabricate a pre-history value. | Approve common-base scope | **Provisional** |
| M-16 | Total shares observation age | Export distinguishes directly observed as-of shares, age in trading sessions, and missing; sampled rows are not promoted. | Report age distribution. Do not invent a threshold; choose policy from evidence with separate treatment of older but directly observed values. | Required for cap series production | **Data report pending** |
| M-17 | Historical member survivorship | Current classification is not historical membership. | Until dated intervals are verified, calculate only a clearly-labelled current-snapshot/provisional series and do not call it survivorship-bias-free. | Owner approval of fallback wording | **Current snapshot only** |
| M-18 | Official benchmark compatibility | Phase 4 importer and comparer are implemented; official numerical parity and methodology alignment are pending. | Compare only when exact official code/name/history, base, weighting, return, share basis, membership, corporate action and currency/unit conventions are known to match. | Required | **pending_methodology_alignment** |
| M-19 | Relative Strength / Sector Rotation | Analytics require a compatible verified benchmark; relative strength now refuses provisional sector series. | Keep unavailable unless both the benchmark and sector series are verified and aligned. | Follows M-18 | **Blocked** |
| M-20 | Ranking and lookback | Analytics use trading-observation windows; window and calendar semantics must match. | Specify lookback in exchange observations, not raw calendar days. Exclude missing/invalid returns from breadth unchanged counts. | Approve user-facing labels | **Provisional** |

## Non-negotiable calculation rules

1. Use ins_code as identity. Ticker text is not a key.
2. A point-in-time denominator must be directly observed on or before the price date. No future observation may be used for a past date.
3. Sampled, interpolated, bracketed, inferred or current-snapshot share counts must remain distinct from observed history.
4. Current classification is not historical sector membership.
5. Raw action rows and adjusted-price factors are evidence, not automatically verified economic events.
6. Missing price or dividend evidence is not zero return or zero dividend.
7. Total Return must stay blocked for any group/period without complete, verified Ex-date and DPS coverage and an approved reinvestment convention.
8. A provisional current-snapshot backfill must not be described as survivorship-bias-free.
9. Do not mix total-issued-share and free-float methods under one series identifier.
10. Do not silently relabel unverified currency or price units.

## Owner decisions required before production publication

- Approve total-share capitalization vs a separate free-float methodology.
- Confirm monthly equal-weight rebalancing as the published convention.
- Approve gross or net dividend reinvestment and the effective reinvestment date.
- Approve IPO, delisting, rights issue, capital change and group-transfer rules.
- Approve stale-price/suspension policy after the age/coverage audit.
- Approve different base-date handling when coverage is incomplete.
- Approve currency and price-unit interpretation from authoritative documentation.
- Approve benchmark methodology alignment only after exact official source files are archived and compared.
