# Production Audit and Sector Index Execution Runbook

**Objective:** move from verified live paths to a read-only source audit, scoped snapshot, immutable export, isolated Site staging import and per-group readiness report.  
**No deployment:** these commands do not run a collector, change a live schema, write to the operational Sidecar, or publish an index.

## 1. Preconditions

Complete PRODUCTION_DATABASE_IDENTITY_RUNBOOK.md first. Stop unless:

- The actual Source DB path is tied to the running collector/exporter and host mount.
- The active Site Sidecar path is tied to the running API and host mount.
- The Site API reader and intended writers have an understood physical identity relationship.
- A new audit/staging area has enough free disk and does not reside inside the operational Sidecar volume.
- Source DB and Sidecar are not the same physical file.
- The owner has permission to read the source DB and create a separate snapshot/staging file.

The old paths mentioned in earlier reports are examples only. Set every variable below from current host inspection. Do not paste passwords or secrets into this runbook or the returned reports.

## 2. Define verified paths and a new report directory

Run on the host where the verified Source DB and active Sidecar paths are visible:

\`\`\`bash
set -euo pipefail

HOLDERS_REPO=/path/to/checked-out/tsetmc_holders
SITE_REPO=/path/to/checked-out/tsetmc_site
SOURCE_DB=<verified-host-source-db-path>
ACTIVE_SIDECAR=<verified-host-active-sidecar-path>
AUDIT_ROOT=/path/to/separate-storage/sector-index-audit-run-001

test -d "$HOLDERS_REPO"
test -d "$SITE_REPO"
test -f "$SOURCE_DB"
test -f "$ACTIVE_SIDECAR"
test ! -e "$AUDIT_ROOT"
mkdir -p "$AUDIT_ROOT/source" "$AUDIT_ROOT/snapshot" "$AUDIT_ROOT/export" "$AUDIT_ROOT/staging"
df -h "$AUDIT_ROOT"
stat -Lc 'SOURCE dev=%d inode=%i size=%s path=%n' "$SOURCE_DB"
stat -Lc 'SIDECAR dev=%d inode=%i size=%s path=%n' "$ACTIVE_SIDECAR"
\`\`\`

If AUDIT_ROOT already exists, choose a new run identifier. Do not delete/overwrite previous audit output to reuse a directory.

## 3. Run the Provider source audit (read-only)

From the checked-out Provider feature branch:

\`\`\`bash
cd "$HOLDERS_REPO"
git status --short --branch
git rev-parse HEAD
python tools/sector_index_live_source_audit.py \
  --database "$SOURCE_DB" \
  --output "$AUDIT_ROOT/source/source-audit.json" \
  --output-md "$AUDIT_ROOT/source/source-audit.md" \
  --sample-limit 200
\`\`\`

Optional reference reconciliation can be added only when an up-to-date reference file is present:

\`\`\`bash
python tools/sector_index_live_source_audit.py \
  --database "$SOURCE_DB" \
  --reference base=/path/to/current/reference.json \
  --output "$AUDIT_ROOT/source/source-audit-with-reference.json" \
  --output-md "$AUDIT_ROOT/source/source-audit-with-reference.md" \
  --sample-limit 200
\`\`\`

A legacy 724-instrument reference is a comparison input, not a statement that 724 symbols are the full operational universe. Review the full eligible ID register and current group register from source-audit.json. Do not run full integrity_check on a large active database during normal service hours. It is an explicitly expensive optional scan; only consider it on a suitable snapshot/maintenance window.

Review at minimum:

- Eligible/excluded/review/unresolved instrument registers keyed by ins_code.
- Market/kind/decision coverage and current cSecVal/lSecVal groups.
- Price row counts, per-instrument start/end dates, invalid/nonpositive prices and duplicate keys.
- Dated issued-share evidence by basis and data-availability state.
- Price-date to point-in-time share joins, age distributions and missing denominators.
- Corporate actions grouped by source/verification and price-adjustment observations.
- Dividend notices, including how many have Ex-date/DPS; these are still notices, not verified cash events.
- Collection coverage and data-gap reasons.
- WAL/SHM size, page count, page size, file size, schema/index/foreign-key information and optional integrity-check results.

Do not classify an absent daily record as a holiday, no-trade, suspension, not-yet-listed, delisted or collection failure unless separate source evidence proves that state.

## 4. Confirm Sidecar identity without reading it as a source DB

Use the runtime identity reports from PRODUCTION_DATABASE_IDENTITY_RUNBOOK.md for the actual API/refresh-worker Sidecar. Do not run the Provider source auditor against the Site Sidecar; it has a different schema and is not the provider source. Keep the sanitized identity JSON/Markdown separate from source-audit outputs.

Required results:

- API and intended writer Sidecar path/device/inode.
- Host mount source and container mount destination.
- Source DB identity separate from Site Sidecar.
- No unexplained mismatch between API reader and any intended index writer.
- No staging target inside the active Sidecar volume.

If the index writer is not identified, keep it BLOCKED. Do not invent a writer process or run backfill to discover its target.

## 5. Create a scoped, WAL-consistent snapshot

Choose a new destination under the isolated snapshot directory. Check the output does not exist and storage capacity is suitable:

\`\`\`bash
SNAPSHOT_DB="$AUDIT_ROOT/snapshot/sector-index-source.sqlite"
test ! -e "$SNAPSHOT_DB"
df -h "$(dirname "$SNAPSHOT_DB")"
cd "$HOLDERS_REPO"
python tools/create_sector_index_snapshot.py \
  --source-db "$SOURCE_DB" \
  --destination-db "$SNAPSHOT_DB" \
  --minimum-free-gib 1 \
  --max-read-seconds 600 \
  --max-wal-growth-mib 256
\`\`\`

The snapshot tool should fail safely if WAL/SHM preconditions, journal verification, capacity, read-time or WAL-growth limits are not satisfied. Do not change the source journal mode, checkpoint the source WAL or copy the live database with a plain filesystem copy. The resulting snapshot is a new scoped SQLite database with origin metadata; the original source must remain unchanged.

Retain the snapshot command output and verify that the source database identity/size and WAL/SHM measurements remain consistent with the pre-run evidence. Any unexpected source-file mutation is a stop condition.

## 6. Export and verify the source bundle

Pick a new bundle directory; do not use an existing output directory:

\`\`\`bash
BUNDLE_DIR="$AUDIT_ROOT/export/full-v1"
test ! -e "$BUNDLE_DIR"
cd "$HOLDERS_REPO"
python main.py \
  --export-sector-index-data \
  --sector-index-snapshot-db "$SNAPSHOT_DB" \
  --sector-index-output-dir "$BUNDLE_DIR"
python main.py \
  --verify-sector-index-export \
  --sector-index-output-dir "$BUNDLE_DIR"
\`\`\`

Do not add incremental/date/group filters for the initial full staging import. The Site staging adapter intentionally rejects an incremental bundle. Do not use a full-refresh/overwrite mode against an existing bundle directory.

Retain the full bundle unchanged, including manifest, compressed CSV datasets and checksum file. The verifier must report manifest version, file checksums, record counts and dataset reconciliation. Preserve source snapshot ID, schema hash and commit provenance. Do not transform raw actions, dividend notices, current classifications or sampled shares into verified events.

## 7. Import into a new isolated Site staging database

Run on a host where both the exact active Sidecar file and the new bundle are accessible. This command requires the already verified Active Sidecar path solely to guard against collision; it never writes to that file.

\`\`\`bash
STAGING_DB="$AUDIT_ROOT/staging/sector-index-stage.sqlite"
test ! -e "$STAGING_DB"
cd "$SITE_REPO"
git status --short --branch
git rev-parse HEAD
python tools/stage_sector_index_export.py \
  --bundle-dir "$BUNDLE_DIR" \
  --staging-db "$STAGING_DB" \
  --protected-sidecar "$ACTIVE_SIDECAR" \
  --output-json "$AUDIT_ROOT/staging/staging-import.json" \
  --output-md "$AUDIT_ROOT/staging/staging-import.md"
\`\`\`

The CLI requires a new, non-existing target; validates and imports a full bundle through the existing contract adapter; checks staged SQLite integrity using a read-only connection; confirms staging device/inode differs from the protected Sidecar; and rechecks the Sidecar identity after staging.

If the Sidecar is not visible from the host where staging is performed, do not substitute a similarly named file. Run staging on a host/namespace where the verified Sidecar is accessible or defer the import.

## 8. Produce per-group/per-series input readiness

\`\`\`bash
python tools/sector_index_staging_readiness.py \
  --staging-db "$STAGING_DB" \
  --output-json "$AUDIT_ROOT/staging/sector-index-readiness.json" \
  --output-md "$AUDIT_ROOT/staging/sector-index-readiness.md"
\`\`\`

Review all groups and instrument_details. The report is allowed to conclude that a group or series is blocked. In particular:

- Membership from cSecVal/lSecVal is current-snapshot-only until effective dates are evidenced.
- Equal-weight Price Return can be provisional when member prices exist; it is not verified historical performance.
- Cap-weighted Price Return requires directly observed shares-as-of each applied price date; missing as-of rows block the relevant group/series.
- Total Return remains blocked because raw dividend notices are not verified cash-dividend events and complete event coverage/reinvestment convention is not established.
- A zero-row notice table does not mean no dividends. Do not infer zero DPS.
- Missing price rows remain unclassified until calendar/trading-state evidence is available.

The readiness schema is docs/sector_indices/schemas/sector_index_readiness.schema.json.

## 9. Official benchmark reference validation

Phase 4 is mandatory and remains pending_methodology_alignment. No paid endpoint/API credit is authorized by this runbook. Do not label a Fundai-calculated series official.

Once an owner-supplied archived catalogue/history payload and methodology metadata are available, run the offline candidate validator from the Site repository:

```bash
python tools/validate_sector_index_benchmark_reference.py \
  --catalogue-json /path/to/archived-index-catalogue.json \
  --history-json /path/to/archived-index-history.json \
  --methodology-json /path/to/owner-reviewed-methodology.json \
  --index-key <exact-catalogue-key> \
  --official-index-code <exact-official-index-code> \
  --source-url https://www.tsetmc.com/<verified-archive-path> \
  --retrieved-at <ISO-8601-retrieval-timestamp> \
  --output-json "$AUDIT_ROOT/benchmark/candidate-validation.json" \
  --output-md "$AUDIT_ROOT/benchmark/candidate-validation.md"
```

Create the benchmark output directory first and ensure both report paths do not exist. Preserve the raw input files unchanged; the report records raw file SHA-256 and normalized loader hashes. The offline loader rejects Fundai-calculated catalogue entries and duplicate/invalid dates or values. A TSETMC source claim and TSETMC-looking URL are still not independent proof of official publication. The tool deliberately returns pending_methodology_alignment with publication_allowed=false; it does not import the reference into the production benchmark repository or perform numerical parity. Owner review must confirm exact official code/name, base date/value, weighting, membership, share basis, event/dividend treatment, currency/units and rebalance before any comparator or analytics can use it.

No official-history file or approved methodology alignment is currently attached to this audit; do not fabricate a benchmark run.

## 10. Exact artifacts to return

Return the following sanitized files, preserving original names:

1. Host and each relevant container runtime-identity JSON/Markdown report.
2. Active service/container/mount mapping table and deployment revision identifier.
3. source-audit.json and source-audit.md.
4. Snapshot helper output and the snapshot provenance metadata.
5. Full export bundle directory (manifest, checksums and data files), or its immutable archive with SHA-256.
6. Staging-import.json and staging-import.md.
7. sector-index-readiness.json and sector-index-readiness.md.
8. Any official benchmark raw files plus retrieval timestamp, source URL and SHA-256, if owner-authorized reference files exist.

Do not return .env, tokens, passwords, database credentials, shareholder private data outside the stated source contract, or a full environment dump. Production readiness remains blocked until the owner-run reports are reviewed. No index publication or production Sidecar write is authorized by these steps.
