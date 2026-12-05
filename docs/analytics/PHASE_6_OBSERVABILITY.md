# Phase 6 — Feature Store Metrics and Alerting

## Metrics endpoint

The Analytics API exposes a machine-only Prometheus text endpoint:

`GET /analytics/internal/metrics`

The endpoint is disabled unless `ANALYTICS_METRICS_TOKEN` is configured. Scrapers send:

`Authorization: Bearer <ANALYTICS_METRICS_TOKEN>`

The endpoint returns aggregate counts and queue ages only. It never exports user IDs, session IDs, event payloads, or feature values.

Metrics include session and user-rollup pending/running/failed jobs, expired leases, oldest pending age, and stale published materializations.

## Prometheus alert rules

Load `deploy/prometheus/analytics-feature-store-alerts.yml` into Prometheus. Rules cover queue backlog, oldest pending job age, failed jobs, expired leases, and stale materializations.

The application exports metrics and supplies alert rules; the deployment operator remains responsible for configuring a private scrape target and notification receiver. Do not expose the metrics endpoint publicly or reuse Identity/Commerce database credentials.

## Security and operations

- Keep `ANALYTICS_METRICS_TOKEN` in the deployment secret manager.
- Scrape only over the private SaaS backend network.
- Rotate the token when a scraper is decommissioned or suspected compromised.
- Alert on any failed job, expired lease, persistent backlog, or stale published materialization.
