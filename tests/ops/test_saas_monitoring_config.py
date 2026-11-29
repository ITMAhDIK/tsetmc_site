import json
import os
from pathlib import Path

import pytest

from scripts.render_saas_monitoring_config import (
    MonitoringConfigError,
    render_config,
)


def configure(tmp_path, monkeypatch):
    metrics = tmp_path / "metrics.token"
    webhook = tmp_path / "webhook.token"
    metrics.write_text("metrics-token-" + "m" * 40, encoding="utf-8")
    webhook.write_text("alert-webhook-token-" + "w" * 40, encoding="utf-8")
    metrics.chmod(0o600)
    webhook.chmod(0o600)
    monkeypatch.setenv("SAAS_METRICS_TOKEN_FILE", str(metrics))
    monkeypatch.setenv("SAAS_ALERT_WEBHOOK_TOKEN_FILE", str(webhook))
    monkeypatch.setenv("SAAS_ALERT_WEBHOOK_URL", "https://alerts.internal.company.net/hook")
    monkeypatch.setenv("SAAS_ONCALL_OWNER", "platform-oncall")
    return metrics, webhook


def test_monitoring_renderer_wires_prometheus_to_alertmanager_and_owned_receiver(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    output = tmp_path / "output"
    output.mkdir(mode=0o750)
    prom, alert = render_config(output)
    prom_data = json.loads(prom.read_text(encoding="utf-8"))
    alert_data = json.loads(alert.read_text(encoding="utf-8"))

    assert prom_data["global"]["external_labels"]["oncall_owner"] == "platform-oncall"
    assert prom_data["alerting"]["alertmanagers"][0]["static_configs"][0]["targets"] == [
        "saas-alertmanager:9093"
    ]
    receiver = alert_data["receivers"][0]["webhook_configs"][0]
    assert receiver["url"] == "https://alerts.internal.company.net/hook"
    assert receiver["http_config"]["bearer_token_file"] == "/run/secrets/saas_alert_webhook_token"
    assert receiver["send_resolved"] is True
    assert not Path(receiver["http_config"]["bearer_token_file"]).exists()


def test_monitoring_renderer_fails_closed_when_no_https_receiver(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    monkeypatch.setenv("SAAS_ALERT_WEBHOOK_URL", "http://alerts.internal.example/hook")
    with pytest.raises(MonitoringConfigError, match="HTTPS"):
        render_config(tmp_path / "output")


def test_monitoring_renderer_accepts_group_read_only_secrets(tmp_path, monkeypatch):
    metrics, webhook = configure(tmp_path, monkeypatch)
    metrics.chmod(0o440)
    webhook.chmod(0o440)
    output = tmp_path / "output"
    output.mkdir(mode=0o750)
    prom, alert = render_config(output)
    assert prom.is_file() and alert.is_file()


def test_monitoring_renderer_rejects_world_readable_or_symlinked_secrets(tmp_path, monkeypatch):
    metrics, webhook = configure(tmp_path, monkeypatch)
    output = tmp_path / "output"
    output.mkdir(mode=0o750)
    metrics.chmod(0o644)
    with pytest.raises(MonitoringConfigError, match="other users"):
        render_config(output)
    metrics.chmod(0o600)
    alias = tmp_path / "metrics-link"
    alias.symlink_to(metrics)
    monkeypatch.setenv("SAAS_METRICS_TOKEN_FILE", str(alias))
    with pytest.raises(MonitoringConfigError, match="non-symlink"):
        render_config(output)


def test_monitoring_renderer_requires_oncall_owner_and_private_directory(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    output = tmp_path / "output"
    output.mkdir(mode=0o750)
    monkeypatch.delenv("SAAS_ONCALL_OWNER")
    with pytest.raises(MonitoringConfigError, match="SAAS_ONCALL_OWNER"):
        render_config(output)

    monkeypatch.setenv("SAAS_ONCALL_OWNER", "platform-oncall")
    output.chmod(0o777)
    with pytest.raises(MonitoringConfigError, match="directory"):
        render_config(output)
