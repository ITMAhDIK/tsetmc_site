from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from saas_core.admin import service


class FakeCursor:
    def __init__(self):
        self.events = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        self.events.append((query, params))


class FakeTransaction:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeConn:
    def __init__(self):
        self.audit = []

    def cursor(self):
        return FakeCursor()

    def transaction(self):
        return FakeTransaction(self)


def _make_archive(root: Path, migration_id: str):
    directory = root / migration_id
    directory.mkdir(parents=True)
    archive = directory / "tloomberg-saas-migration-20261128T030000Z-123.dump.age"
    payload = b"age-encryption.org/v1\nencrypted-migration"
    archive.write_bytes(payload)
    checksum = Path(str(archive) + ".sha256")
    digest = hashlib.sha256(payload).hexdigest()
    checksum.write_text(digest + "\n", encoding="ascii")
    return archive, checksum, digest


def test_migration_delete_requires_explicit_approval_and_keeps_other_snapshots(tmp_path, monkeypatch):
    root = tmp_path / "migration"
    archive, checksum, _digest = _make_archive(root, "before-release-10")
    other_archive, other_checksum, _ = _make_archive(root, "before-release-11")
    monkeypatch.setenv("SAAS_BACKUP_DIR", str(tmp_path))

    called = []
    def fake_run(command, **kwargs):
        called.append(command)
        if command[1] == "cat":
            if command[2].endswith(".sha256"):
                output = checksum.read_bytes()
            else:
                output = archive.read_bytes()
            return SimpleNamespace(stdout=output)
        return SimpleNamespace(stdout=b"")

    monkeypatch.setattr(service.subprocess, "run", fake_run, raising=False)
    conn = FakeConn()

    with pytest.raises(ValueError, match="explicit migration approval"):
        service.delete_migration_backup(
            conn, actor_id="00000000-0000-4000-8000-000000000001",
            migration_id="before-release-10", confirmed=False,
        )
    assert archive.exists()
    assert not called

    result = service.delete_migration_backup(
        conn, actor_id="00000000-0000-4000-8000-000000000001",
        migration_id="before-release-10", confirmed=True,
    )
    assert result["status"] == "deleted_after_explicit_approval"
    assert not archive.exists()
    assert not checksum.exists()
    assert other_archive.exists()
    assert other_checksum.exists()
