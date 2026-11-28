from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "saas_offsite_backup.sh"


def _write_archive(path: Path, payload: bytes) -> None:
    path.write_bytes(payload)
    Path(str(path) + ".sha256").write_text(
        hashlib.sha256(payload).hexdigest() + "\n", encoding="ascii"
    )


def _prepare(tmp_path: Path):
    backup_dir = tmp_path / "backups" / "daily"
    backup_dir.mkdir(parents=True)
    archive = backup_dir / "tloomberg-saas-daily-20261128T020000Z-123.dump.age"
    _write_archive(archive, b"age-encryption.org/v1\n" + b"encrypted-current-payload")

    old_archive = backup_dir / "tloomberg-saas-daily-20261127T020000Z-122.dump.age"
    _write_archive(old_archive, b"age-encryption.org/v1\n" + b"encrypted-old-payload")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    capture = tmp_path / "rclone-calls.txt"
    fake = bin_dir / "rclone"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "printf '%s\\n' \"$*\" >> \"$RCLONE_CAPTURE\"\n"
        "case \"$1\" in\n"
        "  copyto) exit 0 ;;\n"
        "  lsf)\n"
        "    if [[ \"$2\" == */daily ]]; then\n"
        "      printf 'tloomberg-saas-daily-20261127T020000Z-122.dump.age\\n'\n"
        "    else printf 'object\\n'; fi\n"
        "    exit 0 ;;\n"
        "  deletefile) exit 0 ;;\n"
        "  cat)\n"
        "    if [[ \"$2\" == *.sha256 ]]; then cat \"$RCLONE_LOCAL_CHECKSUM\"\n"
        "    elif [[ \"$2\" == *.dump.age ]]; then\n"
        "      if [[ \"$RCLONE_CORRUPT_REMOTE\" == 1 ]]; then printf 'corrupt'; "
        "else cat \"$RCLONE_LOCAL_ARCHIVE\"; fi\n"
        "    else exit 3; fi; exit 0 ;;\n"
        "esac\n"
        "exit 2\n",
        encoding="utf-8",
    )
    fake.chmod(0o700)
    env = os.environ.copy()
    env.update({
        "SAAS_BACKUP_REMOTE": "s3:private-bucket/tloomberg",
        "SAAS_BACKUP_DIR": str(backup_dir.parent),
        "SAAS_BACKUP_LOCK_HELD": "true",
        "RCLONE_CAPTURE": str(capture),
        "RCLONE_LOCAL_ARCHIVE": str(archive),
        "RCLONE_LOCAL_CHECKSUM": str(Path(str(archive) + ".sha256")),
        "PATH": str(bin_dir) + os.pathsep + env["PATH"],
    })
    return archive, old_archive, capture, env


def test_offsite_backup_prunes_old_daily_only_after_remote_readback(tmp_path):
    archive, old_archive, capture, env = _prepare(tmp_path)
    result = subprocess.run(
        ["bash", str(SCRIPT), str(archive)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = capture.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 9
    assert all("--immutable" in line and "--checksum" in line for line in calls[:2])
    assert archive.name in calls[0]
    assert archive.name + ".sha256" in calls[1]
    assert calls[6] == "lsf s3:private-bucket/tloomberg/daily"
    assert calls[7].startswith("deletefile s3:private-bucket/tloomberg/daily/tloomberg-saas-daily-20261127")
    assert calls[8].endswith("tloomberg-saas-daily-20261127T020000Z-122.dump.age.sha256")
    # Retention only removes the old remote object after remote read-back;\n    # local archives are retained for independent local recovery.\n    assert archive.exists()\n    assert old_archive.exists()\n    assert Path(str(old_archive) + ".sha256").exists()\n    assert "Off-host encrypted backup uploaded and verified:" in result.stdout


def test_offsite_backup_does_not_prune_old_daily_if_remote_readback_fails(tmp_path):
    archive, old_archive, capture, env = _prepare(tmp_path)
    env["RCLONE_CORRUPT_REMOTE"] = "1"
    result = subprocess.run(
        ["bash", str(SCRIPT), str(archive)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 4
    assert "Off-host backup content verification failed" in result.stderr
    assert old_archive.exists()
    assert Path(str(old_archive) + ".sha256").exists()
    calls = capture.read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("deletefile ") for line in calls)


def test_offsite_backup_refuses_plaintext_or_unencrypted_artifacts(tmp_path):
    archive, _old_archive, capture, env = _prepare(tmp_path)
    archive.write_bytes(b"plain postgres custom format")
    result = subprocess.run(
        ["bash", str(SCRIPT), str(archive)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "age encryption header" in result.stderr
    assert not capture.exists()


def test_offsite_backup_rejects_checksum_mismatch_before_network_upload(tmp_path):
    archive, _old_archive, capture, env = _prepare(tmp_path)
    Path(str(archive) + ".sha256").write_text("0" * 64, encoding="ascii")
    result = subprocess.run(
        ["bash", str(SCRIPT), str(archive)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 3
    assert "SHA-256 verification failed" in result.stderr
    assert not capture.exists()


def test_offsite_backup_requires_named_remote_and_encrypted_archive(tmp_path):
    archive, _old_archive, capture, env = _prepare(tmp_path)
    env["SAAS_BACKUP_REMOTE"] = str(tmp_path / "local-folder")
    result = subprocess.run(
        ["bash", str(SCRIPT), str(archive)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "rclone remote" in result.stderr
    assert not capture.exists()
