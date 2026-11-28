from __future__ import annotations

import hashlib
from pathlib import Path

from saas_core.admin.service import list_backup_catalog, prune_backup_catalog


def _archive(root: Path, kind: str, stamp: str, pid: int, migration_id: str | None = None):
    directory = root / kind
    if migration_id:
        directory = directory / migration_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"tloomberg-saas-{kind}-{stamp}-{pid}.dump.age"
    payload = b"age-encryption.org/v1\n" + f"encrypted-{kind}-{stamp}-{pid}".encode()
    path.write_bytes(payload)
    Path(str(path) + ".sha256").write_text(hashlib.sha256(payload).hexdigest() + "\n", encoding="ascii")
    return path


def test_backup_retention_is_class_scoped_and_never_prunes_migrations(tmp_path, monkeypatch):
    root = tmp_path / "backups"
    monkeypatch.setenv("SAAS_BACKUP_DIR", str(root))

    daily = [_archive(root, "daily", f"202611{day:02d}T020000Z", day) for day in (25, 26, 27)]
    weekly = [_archive(root, "weekly", f"202610{day:02d}T030000Z", day) for day in (4, 11, 18, 25, 26)]
    monthly = [
        _archive(root, "monthly", f"2025{month:02d}01T040000Z", month)
        for month in range(1, 13)
    ] + [_archive(root, "monthly", "20260101T040000Z", 13)]
    migration_a = [_archive(root, "migration", f"20261128T05000{n}Z", n, "migration-001") for n in (1, 2)]
    migration_b = [_archive(root, "migration", "20261128T060000Z", 3, "migration-002")]

    result = prune_backup_catalog()
    assert len(result["removed"]) == 2 + 1 + 1

    assert [p.exists() for p in daily] == [False, False, True]
    assert [p.exists() for p in weekly] == [False, True, True, True, True]
    assert [p.exists() for p in monthly] == [False] + [True] * 12
    assert all(p.exists() for p in migration_a + migration_b)
    assert all(Path(str(p) + ".sha256").exists() for p in migration_a + migration_b)


def test_backup_catalog_verifies_age_header_and_sha_and_keeps_migration_metadata(tmp_path, monkeypatch):
    root = tmp_path / "backups"
    monkeypatch.setenv("SAAS_BACKUP_DIR", str(root))
    daily = _archive(root, "daily", "20261128T020000Z", 99)
    migration = _archive(root, "migration", "20261128T030000Z", 100, "migration-before-release-7")

    bad = _archive(root, "weekly", "20261128T040000Z", 101)
    Path(str(bad) + ".sha256").write_text("0" * 64, encoding="ascii")

    catalog = list_backup_catalog()
    assert len(catalog["daily"]) == 1
    assert catalog["daily"][0]["integrity"] == "verified"
    assert len(catalog["migration"]) == 1
    assert catalog["migration"][0]["integrity"] == "verified"
    assert daily.name == catalog["daily"][0]["id"]
    assert migration.name == catalog["migration"][0]["id"]
    assert catalog["migration"][0]["migration_id"] == "migration-before-release-7"
    assert len(catalog["weekly"]) == 1
    assert catalog["weekly"][0]["integrity"] == "invalid"
