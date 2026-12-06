# Repository Working Instructions

## Mandatory architecture document

Before changing any code, schema, migration, workflow, deployment, data processing, API, or frontend data access related to the Tloomberg data pipeline, read:

- DATA_PIPELINE_MASTER_PLAN.md — authoritative architecture and phased implementation plan.
- docs/architecture/DATA_OWNERSHIP.md and relevant API/service contracts when touching existing domain services.
- The relevant service README and deployment Compose file.

The master plan is binding. Do not implement shortcuts that violate data ownership, incremental processing, lineage, quality, publishing, privacy, or release requirements.

## Branch and scope rules

- For this initiative, work only on branch Data_Pipeline.
- Do not switch to or modify main, own_index, database-optimizer, or unrelated feature branches.
- Do not merge, deploy, or modify production data unless explicitly authorized by the repository owner.
- Keep changes scoped to the currently authorized phase. Do not silently start later phases.
- Do not mix Investor Network algorithms with Sector Index methodology. They are separate domain modules and may only share approved data contracts/features.

## Existing system protection

- Inspect the current implementation before adding a new abstraction or database.
- Preserve existing service ownership and PostgreSQL database/role boundaries.
- Never access another service's private tables directly without an approved contract/ADR.
- Do not create duplicate sources of truth.
- Do not delete, rename, or rewrite existing databases, migrations, production files, or generated datasets as a cleanup shortcut.
- Do not assume a single central database exists.

## Data correctness and performance

- No Excel/CSV parsing or heavy historical calculation in browser code or page requests.
- Raw inputs are immutable; corrections create new versions.
- All processing must be idempotent, traceable, bounded in memory, and recoverable.
- Use incremental invalidation through explicit dependencies; do not trigger global rebuilds without evidence and approval.
- Do not publish partial or unvalidated output as current.
- Keep public datasets separate from user/private data.
- Preserve explicit identity schemes, null semantics, units, dates, and Point-in-Time behavior.
- For Investor Network regression, use the approved 47-workbook fixture; do not run the entire 355-object source repository unless explicitly requested.

## Implementation and verification

- Read the relevant phase scope and acceptance gate in the master plan.
- Add/update tests before claiming completion.
- Run targeted tests first, then relevant integration/regression tests.
- Report exact commands, fixture/dataset, test counts, skipped tests, failures, and environment.
- Never claim tests passed if they were not run.
- Include migrations, rollback strategy, operational docs, and observability when relevant.
- Update docs/data-platform/IMPLEMENTATION_STATUS.md and ADRs when implementation decisions/status change.
- Keep commits small and explain the phase and scope in commit messages.
- Do not weaken or remove tests just to make CI green.

## Completion rule

A phase is complete only after its acceptance criteria are met, test evidence is recorded, documentation is updated, and the owner has reviewed/accepted the result. Code presence alone is not acceptance.
