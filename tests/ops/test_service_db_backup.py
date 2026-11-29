from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _run(script: str, *args: str, env: dict[str, str] | None = None):
    return subprocess.run(
        ["bash", str(SCRIPTS / script), *args],
        cwd=ROOT,
        env={**os.environ, **(env or {})},
        text=True,
        capture_output=True,
        check=False,
    )


def test_service_backup_scripts_are_valid_bash():
    for name in ("service_db_backup.sh", "service_db_restore_verify.sh", "service_offsite_backup.sh"):
        result = subprocess.run(["bash", "-n", str(SCRIPTS / name)], text=True, capture_output=True)
        assert result.returncode == 0, result.stderr


def test_generic_backup_refuses_non_owned_service_names():
    result = _run("service_db_backup.sh", "market")
    assert result.returncode == 2
    assert "identity|crm|notification" in result.stderr


def test_generic_restore_refuses_non_owned_service_names():
    result = _run("service_db_restore_verify.sh", "commerce", "backup.dump.age")
    assert result.returncode == 2
    assert "identity|crm|notification" in result.stderr


def test_generic_offsite_uploader_requires_rclone_remote_and_encrypted_archive(tmp_path):
    result = _run(
        "service_offsite_backup.sh", "identity", str(tmp_path / "missing.dump.age"),
        env={"IDENTITY_BACKUP_REMOTE": str(tmp_path / "local-folder")},
    )
    assert result.returncode == 2
    assert "rclone remote" in result.stderr


def test_generic_backup_requires_service_specific_database_and_key():
    result = _run("service_db_backup.sh", "identity")
    assert result.returncode != 0
    assert "IDENTITY_BACKUP_DATABASE_URL" in result.stderr
