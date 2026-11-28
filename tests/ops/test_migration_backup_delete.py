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
    monkeypatch.setenv("SAAS_BACKUP_REMOTE", "s3:private-bucket/tloomberg")
    monkeypatch.setenv("SAAS_BACKUP_LOCK_PATH", str(tmp_path / ".backup.lock"))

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

    monkeypatch.setattr(service.subprocess, "run", fake_run)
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
    assert [command[1] for command in called] == ["cat", "cat", "deletefile", "deletefile"]
    assert all("s3:private-bucket/tloomberg/migration/before-release-10/" in command[-1]
               for command in called)

def test_migration_delete_rejects_unexpected_files_without_touching_remote(tmp_path, monkeypatch):
    root = tmp_path / "migration"
    archive, checksum, _digest = _make_archive(root, "before-release-12")
    unexpected = archive.parent / "operator-notes.txt"
    unexpected.write_text("must not be deleted implicitly", encoding="utf-8")
    monkeypatch.setenv("SAAS_BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("SAAS_BACKUP_REMOTE", "s3:private-bucket/tloomberg")
    monkeypatch.setenv("SAAS_BACKUP_LOCK_PATH", str(tmp_path / ".backup.lock"))

    called = []
    monkeypatch.setattr(
        service.subprocess,
        "run",
        lambda command, **kwargs: (called.append(command) or SimpleNamespace(stdout=b"")),
    )

    with pytest.raises(RuntimeError, match="unexpected file"):
        service.delete_migration_backup(
            FakeConn(),
            actor_id="00000000-0000-4000-8000-000000000001",
            migration_id="before-release-12",
            confirmed=True,
        )

    assert archive.exists()
    assert checksum.exists()
    assert unexpected.exists()
    assert called == []


def test_migration_delete_verifies_every_remote_archive_before_any_deletion(tmp_path, monkeypatch):
    root = tmp_path / "migration"
    archive, checksum, _digest = _make_archive(root, "before-release-13")
    monkeypatch.setenv("SAAS_BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("SAAS_BACKUP_REMOTE", "s3:private-bucket/tloomberg")
    monkeypatch.setenv("SAAS_BACKUP_LOCK_PATH", str(tmp_path / ".backup.lock"))

    called = []

    def corrupt_remote_archive(command, **kwargs):
        called.append(command)
        if command[1] == "cat" and not command[2].endswith(".sha256"):
            return SimpleNamespace(stdout=b"corrupt remote payload")
        if command[1] == "cat":
            return SimpleNamespace(stdout=checksum.read_bytes())
        return SimpleNamespace(stdout=b"")

    monkeypatch.setattr(service.subprocess, "run", corrupt_remote_archive)
    with pytest.raises(RuntimeError, match="failed checksum verification"):
        service.delete_migration_backup(
            FakeConn(),
            actor_id="00000000-0000-4000-8000-000000000001",
            migration_id="before-release-13",
            confirmed=True,
        )

    assert archive.exists()
    assert checksum.exists()
    assert not any(command[1] == "deletefile" for command in called)

