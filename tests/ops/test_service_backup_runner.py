from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
SYSTEMD = ROOT / "deploy" / "systemd"


def test_backup_runner_is_valid_bash_and_restricts_supported_service_names():
    syntax = subprocess.run(
        ["bash", "-n", str(SCRIPTS / "run_service_offsite_backup.sh")],
        capture_output=True,
        text=True,
    )
    assert syntax.returncode == 0, syntax.stderr

    result = subprocess.run(
        ["bash", str(SCRIPTS / "run_service_offsite_backup.sh"), "market"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "commerce|analytics|identity|crm|notification" in result.stderr


def test_systemd_backup_template_uses_one_service_env_and_private_runner():
    service = (SYSTEMD / "tloomberg-service-offsite-backup@.service").read_text()
    timer = (SYSTEMD / "tloomberg-service-offsite-backup@.timer").read_text()

    assert "EnvironmentFile=/etc/tloomberg/%i-backup.env" in service
    assert "run_service_offsite_backup.sh %i" in service
    assert "User=tloomberg-backup" in service
    assert "Group=tloomberg-backup" in service
    assert "NoNewPrivileges=true" in service
    assert "ProtectSystem=strict" in service
    assert "ReadWritePaths=/var/backups/tloomberg" in service
    assert "OnCalendar=*-*-* 02:30:00 UTC" in timer
    assert "RandomizedDelaySec=20m" in timer
    assert "Persistent=true" in timer
    assert "Unit=tloomberg-service-offsite-backup@%i.service" in timer


def test_offsite_runner_routes_each_service_to_its_own_backup_and_upload_scripts():
    content = (SCRIPTS / "run_service_offsite_backup.sh").read_text()

    for script in (
        "commerce_db_backup.sh",
        "commerce_offsite_backup.sh",
        "analytics_db_backup.sh",
        "analytics_offsite_backup.sh",
        "service_db_backup.sh",
        "service_offsite_backup.sh",
    ):
        assert script in content
    assert 'backup_script="service_db_backup.sh"' in content
    assert 'upload_script="service_offsite_backup.sh"' in content


def test_each_scheduled_service_has_independent_backup_remote_in_environment_example():
    env = (ROOT / ".env.saas.example").read_text()
    for service in ("COMMERCE", "ANALYTICS", "IDENTITY", "CRM", "NOTIFICATION"):
        assert f"{service}_BACKUP_DATABASE_URL=" in env
        assert f"{service}_BACKUP_DIR=" in env
        assert f"{service}_BACKUP_AGE_RECIPIENT=" in env
        assert f"{service}_BACKUP_REMOTE=" in env
