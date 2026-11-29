"""The backup/retention lock path has a single definition and keeps its contract."""
from pathlib import Path

from saas_core.admin import service as admin_service


def test_default_lock_path_is_unchanged_dev_fallback():
    assert admin_service._backup_lock_path({}) == Path("/tmp/tloomberg-saas-backup.lock")
    assert admin_service.DEFAULT_BACKUP_LOCK_PATH == "/tmp/tloomberg-saas-backup.lock"


def test_environment_override_wins_like_production_compose():
    env = {"SAAS_BACKUP_LOCK_PATH": "/var/backups/tloomberg-saas/.backup.lock"}
    assert admin_service._backup_lock_path(env) == Path("/var/backups/tloomberg-saas/.backup.lock")


def test_backup_and_retention_paths_share_the_same_helper():
    source = Path(admin_service.__file__).read_text(encoding="utf-8")
    assert source.count("_backup_lock_path(") == 3  # definition + request_backup + retention delete
    assert '"/tmp/tloomberg-saas-backup.lock"' in source and source.count('"/tmp/tloomberg-saas-backup.lock"') == 1
