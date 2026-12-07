# Phase 3 — Repository Cleanup & Validation

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `main`  
**Baseline:** `4dd566fa6e543623e8e43dba98fa2ca93c717677`

## Architecture decision

This repository is a consumer and calculation/API layer for market and ownership data produced upstream. It must not ingest sample Excel workbooks or create a second investor-data collection pipeline.

The established runtime contract is retained:

1. The upstream project supplies the TSETMC holdings SQLite source.
2. The existing market refresh/projection component maintains the shared Sidecar where required by the Market Data and Ownership read models.
3. Portfolio reads the source database and Sidecar in read-only mode (`mode=ro`, `PRAGMA query_only=ON`).
4. Existing Portfolio domain logic performs investor lookup, historical portfolio reconstruction and sector-affinity calculations. The same calculation implementation is reused; no duplicate Excel-based resolver is kept.
5. The dashboard continues to use the live investor-history and portfolio API-backed views.

This phase does not create a new Pipeline, collector, workbook ingestion process, or separate copy of the upstream market facts.

## Repository cleanup

Removed the obsolete static/sample path:

- The 14 committed investor workbook samples under `docs/data/workbooks/`.
- The browser module that downloaded the separate affinity test-data workbook set and calculated a demo network in the browser.
- The static workbook inspection, static investor-demo builder and one-off workbook identity audit scripts.
- The unused standalone investor preview HTML copies and their network CSS/JS assets.
- The associated workbook-specific Pages workflow steps.

The sample-only `investor-network` tab is removed rather than showing fabricated or stale workbook-derived results. The existing Portfolio API sector-affinity calculation and investor-history view remain.

An ignore rule prevents future investor workbook samples from being accidentally committed under `docs/data/workbooks/`.

## Docker review

The existing Portfolio image already follows the intended boundary:

- Non-root UID/GID 10001.
- Includes the established Portfolio service and sector-affinity implementation.
- Does not include an Excel reader, collector or workbook pipeline.
- Production Compose mounts the upstream source database read-only and shares the Sidecar volume for SQLite coordination.
- Portfolio SQL connections use read-only URIs and `query_only`; the refresh worker remains the designated Sidecar projection writer.

No Docker runtime changes were necessary; this phase adds regression coverage for the existing boundary instead of changing a working deployment contract.

## GitHub Actions

- Removed obsolete workbook inspection, sample generation and workbook-specific audit steps.
- Kept dashboard JSX, authentication/navigation, SaaS, schema and screener XLSX contract checks.
- Separated static build/validation from deployment. The build and artifact upload run independently; the deploy job runs only when the repository variable `GITHUB_PAGES_ENABLED=true` is set, after the operator enables Pages with the GitHub Actions source. This avoids treating an unconfigured repository Pages site as a code/test failure.
- The complete Python suite continues to run on pushes to `main`; it now includes the repository-cleanup and read-only data-contract regression tests.

## Validation gates

- No committed investor workbook samples remain in the site repository.
- No dashboard runtime reference to the sample workbook network remains.
- Portfolio still consumes the upstream source and Sidecar read-only.
- Docker Compose and the Portfolio image preserve the read-only source boundary.
- Pages deployment no longer invokes a static workbook pipeline.
- Full Python/PostgreSQL integration suite and SaaS security/Docker workflow must pass on the resulting commit.

## One-time Pages deployment setup

To enable the optional deploy job, set **Settings → Pages → Build and deployment → Source = GitHub Actions**, then add the repository Actions variable `GITHUB_PAGES_ENABLED` with value `true`. Until both settings are present, validation and artifact generation still run, while the deploy job is intentionally skipped.

## Operational boundary

No production database was modified, no production migration was run, no live source database was mounted, and no deployment or data deletion outside Git history was performed by this repository cleanup.
