# Production Database Identity Runbook

**Purpose:** establish the physical identity of the source SQLite database, the Site API Sidecar, any refresh/index writer Sidecar, and the isolated staging database.  
**Mode:** diagnostic only. The included identity tool opens SQLite files with mode=ro and query_only=ON. It does not migrate, checkpoint, write, or repair WAL files.

## 1. Safety requirements

1. Do not guess a path from an old report or a basename such as site_data.sqlite.
2. Do not run collectors, migrations, refresh workers, schema initialization or index backfill as part of this identity audit.
3. Do not share .env files, docker compose config output, environment dumps, credentials, tokens or passwords.
4. Run the inspection from the actual Docker host. If host and container namespaces differ, also run inside each relevant container.
5. Do not create a staging database in the active Sidecar directory or volume.
6. If the deployed services do not match docker-compose.market.production.yml, inspect the actual deployment definition instead; repository configuration alone is not production proof.

## 2. Identify active containers and actual mounts

Run on the Docker host from the deployment directory:

\`\`\`bash
docker compose -f docker-compose.market.production.yml ps
\`\`\`

Record only container IDs and service names. Do not print resolved Compose environment values.

Inspect the mounts of the actual running services. A service which is absent should be recorded as absent, not assumed to be running:

\`\`\`bash
for service in market-api market-refresh-worker market-initial-refresh market-data-api ownership-api portfolio-api screener-api; do
  cid="$(docker compose -f docker-compose.market.production.yml ps -q "$service" 2>/dev/null)"
  if [ -n "$cid" ]; then
    echo "SERVICE=$service CONTAINER=$cid"
    docker inspect "$cid" --format '{{range .Mounts}}{{printf "TYPE=%s SOURCE=%s DESTINATION=%s RW=%t\n" .Type .Source .Destination .RW}}{{end}}'
  else
    echo "SERVICE=$service STATE=not-running-or-not-defined"
  fi
done
\`\`\`

For the Sidecar volume, inspect its mount source only after confirming the actual volume name from the containers:

\`\`\`bash
docker volume ls
docker volume inspect <verified-volume-name>
\`\`\`

Do not assume the Docker volume's host mountpoint. Use the actual mount data returned by the current container. For each container, map the path inside the container to the mount's host source and destination. If multiple mounts overlap, choose the deepest matching destination.

## 3. Capture host and process-visible database identity

Pull/check out the own_index branch in a separate audit workspace. Do not run a working-tree update against the live application. The script requires explicit role=path arguments and refuses to overwrite report files.

On the host, use the actual paths established in step 2:

\`\`\`bash
mkdir -p ./sector-index-audit/identity
python tools/sector_index_runtime_database_identity.py \
  --runtime-context docker-host \
  --database source_host=<verified-host-source-db-path> \
  --database sidecar_host=<verified-host-sidecar-path> \
  --output-json ./sector-index-audit/identity/host.json \
  --output-md ./sector-index-audit/identity/host.md
\`\`\`

This host report records visible process arguments, environment variables from a strict database-path allowlist, mountinfo, resolved paths, stat device/inode, WAL/SHM presence and SQLite database_list/journal/page metadata. Only database-related allowlisted environment values are emitted; secrets are not read or printed.

The identity script reports a missing API, refresh worker or index writer as a blocker. That is intentional. The sector-index package is a calculation library; the repository's Compose file does not by itself establish that a production index-writer process is configured or running.

## 4. Capture each container namespace

If the host's /proc view or mount mapping is not sufficient, copy the diagnostic script into the running container's writable temporary filesystem. This is not an application image change and must not be copied into the application directory:

\`\`\`bash
API_CID="$(docker compose -f docker-compose.market.production.yml ps -q market-api)"
docker cp tools/sector_index_runtime_database_identity.py \
  "$API_CID":/tmp/sector_index_runtime_database_identity.py
docker compose -f docker-compose.market.production.yml exec -T market-api \
  python /tmp/sector_index_runtime_database_identity.py \
  --runtime-context market-api-container \
  --database source_container=/data/source/market.sqlite \
  --database sidecar_container=/var/lib/tloomberg/site_data.sqlite \
  --output-json /tmp/sector-index-api-identity.json \
  --output-md /tmp/sector-index-api-identity.md
docker cp "$API_CID":/tmp/sector-index-api-identity.json ./sector-index-audit/identity/
docker cp "$API_CID":/tmp/sector-index-api-identity.md ./sector-index-audit/identity/
\`\`\`

Repeat with the actual refresh-worker container, changing service name, input paths and report names. For example, only if that service exists and is running:

\`\`\`bash
WORKER_CID="$(docker compose -f docker-compose.market.production.yml ps -q market-refresh-worker)"
docker cp tools/sector_index_runtime_database_identity.py \
  "$WORKER_CID":/tmp/sector_index_runtime_database_identity.py
docker compose -f docker-compose.market.production.yml exec -T market-refresh-worker \
  python /tmp/sector_index_runtime_database_identity.py \
  --runtime-context refresh-worker-container \
  --database source_container=/data/source/market.sqlite \
  --database sidecar_container=/var/lib/tloomberg/site_data.sqlite \
  --output-json /tmp/sector-index-worker-identity.json \
  --output-md /tmp/sector-index-worker-identity.md
docker cp "$WORKER_CID":/tmp/sector-index-worker-identity.json ./sector-index-audit/identity/
docker cp "$WORKER_CID":/tmp/sector-index-worker-identity.md ./sector-index-audit/identity/
\`\`\`

If service names or mount paths differ, use the inspected values rather than these examples. Do not execute a refresh-worker command; only execute the diagnostic script in an already-running container.

The host-side report and each container-side report must be retained separately. A matching filename does not prove that the files are identical. Compare resolved mount mapping and device/inode where the namespace makes them comparable. If device numbers differ because of namespace virtualization, retain the mount-source evidence and explicitly mark the cross-namespace physical comparison unresolved.

## 5. Establish reader/writer relationship

The required evidence is:

| Role | Evidence needed |
|---|---|
| API reader | Running process and exact DB path used by the running API |
| Existing refresh worker | Running process, exact Sidecar path and host/container mount mapping |
| Sector Index writer/backfill | Exact scheduled/worker process or operator command and DB target |
| Source DB | Exact source DB file path used by the collector/exporter and its read-only mount |
| Staging DB | New path and device/inode different from the operational Sidecar |

The Site API route for Sector Indices now opens the existing Sidecar directly in read-only mode. The general legacy SiteApi.sidecar() helper remains write-capable for other services; the Sector Index GET route must not call it.

If no independent Sector Index writer process is identified, do not create one during this audit. Report writer identity as BLOCKED and keep index calculation in an isolated staging copy. If a future writer is intentionally a one-shot operator job, record its exact command, target DB, owner and execution window before any production change request; this audit itself must not run it.

## 6. Acceptance criteria

The identity audit is accepted only when all of the following are evidenced:

- The API process is identified and its effective Sidecar path is established.
- The Sidecar path is mapped to a real host mount source.
- The actual refresh/other writer processes (if present) are identified with their paths.
- The API reader and every intended index writer point to the same intended physical Sidecar, or an explicit separate-read-model design is documented.
- The Source DB is a separate physical file and is mounted read-only for Site services.
- Any staging DB has a different physical identity from the operational Sidecar and is stored outside the active volume.
- SQLite database_list, journal mode, WAL and SHM metadata are captured without writes.
- No path ambiguity, symlink surprise, duplicate mount, or missing process remains unexplained.

A successful script exit is not enough when the runtime process or writer is missing. The JSON report's issues list and actual mount mapping must be reviewed.

## 7. Files to return

Return only sanitized files:

- host.json and host.md
- market-api container identity JSON/Markdown
- refresh-worker container identity JSON/Markdown (if the service exists)
- a short text table listing service, container ID, mount source, mount destination, read/write mode
- the deployment file/revision identifier actually used

Do not send .env, credentials, tokens, passwords or an unredacted full Docker inspect environment block.
