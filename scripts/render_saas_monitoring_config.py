#!/usr/bin/env python3
"""Render private Prometheus/Alertmanager config from protected runtime settings."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit


class MonitoringConfigError(ValueError):
    """Monitoring receiver or credential configuration is unsafe/incomplete."""


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise MonitoringConfigError(f"{name} is required")
    return value


def _read_secret_file(name: str) -> str:
    path = Path(_required(name))
    try:
        metadata = path.lstat()
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise MonitoringConfigError(f"{name} cannot be read") from exc
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise MonitoringConfigError(f"{name} must reference a regular, non-symlink file")
    permissions = stat.S_IMODE(metadata.st_mode)
    if metadata.st_uid != os.geteuid() or not permissions & 0o400 or permissions & 0o027:
        raise MonitoringConfigError(
            f"{name} must be owned by the renderer user, owner-readable, not group-writable, and not accessible by other users"
        )
    if len(value) < 32 or "\n" in value or "\r" in value:
        raise MonitoringConfigError(f"{name} must contain a single secret of at least 32 characters")
    return str(path)


def _webhook_url(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.fragment or parsed.query
            or parsed.hostname.lower().endswith((".example", ".invalid"))
            or parsed.hostname.lower() in {"example.com", "example.net", "example.org", "localhost"}):
        raise MonitoringConfigError("SAAS_ALERT_WEBHOOK_URL must be an HTTPS URL without credentials or fragment")
    return value


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o640)
    temporary.replace(path)


def render_config(output_dir: str | Path) -> tuple[Path, Path]:
    owner = _required("SAAS_ONCALL_OWNER")
    if len(owner) > 120 or re.search(r"[\r\n\x00-\x1f]", owner):
        raise MonitoringConfigError("SAAS_ONCALL_OWNER must be a short single-line team or person identifier")
    webhook_url = _webhook_url(_required("SAAS_ALERT_WEBHOOK_URL"))
    webhook_token_file = _read_secret_file("SAAS_ALERT_WEBHOOK_TOKEN_FILE")
    metrics_token_file = _read_secret_file("SAAS_METRICS_TOKEN_FILE")
    output = Path(output_dir)

    prometheus = {
        "global": {
            "scrape_interval": "15s",
            "scrape_timeout": "5s",
            "evaluation_interval": "15s",
            "external_labels": {"environment": "production", "oncall_owner": owner},
        },
        "rule_files": ["/etc/prometheus/alerts.yml"],
        "alerting": {
            "alertmanagers": [
                {"static_configs": [{"targets": ["saas-alertmanager:9093"]}]}
            ]
        },
        "scrape_configs": [
            {
                "job_name": "tloomberg-saas-api",
                "metrics_path": "/internal/metrics",
                "scheme": "http",
                "authorization": {
                    "type": "Bearer",
                    "credentials_file": metrics_token_file,
                },
                "static_configs": [{"targets": ["saas-api:8000"]}],
            }
        ],
    }
    alertmanager = {
        "global": {"resolve_timeout": "5m"},
        "route": {
            "receiver": "saas-oncall-webhook",
            "group_by": ["alertname", "service", "severity"],
            "group_wait": "30s",
            "group_interval": "5m",
            "repeat_interval": "4h",
        },
        "receivers": [
            {
                "name": "saas-oncall-webhook",
                "webhook_configs": [
                    {
                        "url": webhook_url,
                        "send_resolved": True,
                        "max_alerts": 10,
                        "http_config": {"bearer_token_file": "/run/secrets/saas_alert_webhook_token"},
                    }
                ],
            }
        ],
    }
    prom_path = output / "prometheus.json"
    alert_path = output / "alertmanager.json"
    _write_json(prom_path, prometheus)
    _write_json(alert_path, alertmanager)
    return prom_path, alert_path


def main() -> int:
    try:
        output = os.getenv("SAAS_ALERTING_CONFIG_DIR", "/etc/saas-alerting")
        prometheus, alertmanager = render_config(output)
    except (MonitoringConfigError, OSError) as exc:
        print(f"Monitoring configuration blocked: {exc}", file=sys.stderr)
        return 2
    print(f"Rendered private monitoring configuration: {prometheus.name}, {alertmanager.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
