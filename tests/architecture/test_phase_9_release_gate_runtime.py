"""Runtime tests for the Phase 9 production release gate.

These tests execute the actual preflight script, migration entrypoints and
Docker Compose dependency semantics. They never connect to a real database or
deploy the production stack.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATION_COMMANDS = (
    ("identity", "scripts/manage_identity_migrations.py", "IDENTITY_MIGRATION_DATABASE_URL", "IDENTITY_EXPECTED_DATABASE_NAME", "identity_db"),
    ("commerce", "scripts/manage_commerce_migrations.py", "COMMERCE_MIGRATION_DATABASE_URL", "COMMERCE_EXPECTED_DATABASE_NAME", "commerce_db"),
    ("analytics", "scripts/manage_analytics_migrations.py", "ANALYTICS_MIGRATION_DATABASE_URL", "ANALYTICS_EXPECTED_DATABASE_NAME", "analytics_db"),
    ("saas", "scripts/manage_saas_migrations.py", "SAAS_MIGRATION_DATABASE_URL", "SAAS_EXPECTED_DATABASE_NAME", "saas_db"),
    ("crm", "scripts/manage_crm_migrations.py", "CRM_MIGRATION_DATABASE_URL", "CRM_EXPECTED_DATABASE_NAME", "crm_db"),
    ("notification", "scripts/manage_notification_migrations.py", "NOTIFICATION_MIGRATION_DATABASE_URL", "NOTIFICATION_EXPECTED_DATABASE_NAME", "notification_db"),
)


def _valid_evidence() -> dict:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    verified = (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    expires = (now + timedelta(days=2)).isoformat().replace("+00:00", "Z")
    from scripts.saas_production_preflight import REQUIRED_GATES

    return {
        "version": 1,
        "gates": {
            name: {
                "status": "verified",
                "owner": "CI runtime test owner",
                "evidence_ref": f"ci://phase9/{name}/evidence",
                "verified_at": verified,
                "expires_at": expires,
            }
            for name in REQUIRED_GATES
        },
    }


@pytest.mark.parametrize("service,script,url_var,name_var,db_name", MIGRATION_COMMANDS)
def test_direct_remote_migration_invocation_cannot_bypass_missing_release_evidence(
    service: str, script: str, url_var: str, name_var: str, db_name: str
):
    env = os.environ.copy()
    env.pop("SAAS_RELEASE_EVIDENCE_FILE", None)
    env[url_var] = f"postgresql://migration:secret@db.example.invalid:5432/{db_name}?sslmode=verify-full"
    env[name_var] = db_name
    result = subprocess.run(
        [os.sys.executable, script, "--apply"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, f"{service} migration unexpectedly accepted a remote DSN"
    assert "SAAS_RELEASE_EVIDENCE_FILE is required" in combined, combined
    assert "could not translate host name" not in combined.lower()
    assert "connection refused" not in combined.lower()


def test_production_mode_requires_evidence_even_when_migration_database_is_local(monkeypatch):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SAAS_RELEASE_EVIDENCE_FILE", raising=False)
    with pytest.raises(RuntimeError, match="SAAS_RELEASE_EVIDENCE_FILE is required"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@127.0.0.1:5432/app", "test"
        )


def test_hostaddr_only_remote_dsn_cannot_hide_behind_libpq_localhost_default(monkeypatch):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    monkeypatch.delenv("SAAS_RELEASE_EVIDENCE_FILE", raising=False)
    with pytest.raises(RuntimeError, match="SAAS_RELEASE_EVIDENCE_FILE is required"):
        enforce_remote_migration_release_gate(
            "hostaddr=203.0.113.10 dbname=app user=migrator", "test"
        )


def test_direct_remote_migration_rejects_invalid_and_expired_evidence(tmp_path: Path):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps({"version": 1, "gates": {}}), encoding="utf-8")
    evidence_path.chmod(0o400)
    os.environ["SAAS_RELEASE_EVIDENCE_FILE"] = str(evidence_path)
    try:
        with pytest.raises(RuntimeError, match="production release evidence"):
            enforce_remote_migration_release_gate(
                "postgresql://migration:secret@db.example.invalid:5432/app", "test"
            )
        expired = _valid_evidence()
        for item in expired["gates"].values():
            item["expires_at"] = "2000-01-01T00:00:00Z"
        evidence_path.chmod(0o600)
        evidence_path.write_text(json.dumps(expired), encoding="utf-8")
        evidence_path.chmod(0o400)
        with pytest.raises(RuntimeError, match="expired"):
            enforce_remote_migration_release_gate(
                "postgresql://migration:secret@db.example.invalid:5432/app", "test"
            )
    finally:
        os.environ.pop("SAAS_RELEASE_EVIDENCE_FILE", None)


@pytest.mark.skipif(
    shutil.which("docker") is None,
    reason="Docker is required for production Compose gate runtime integration",
)
def test_compose_does_not_start_migration_or_api_when_real_release_gate_fails(tmp_path: Path):
    version = subprocess.run(
        ["docker", "compose", "version"],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if version.returncode:
        pytest.skip("Docker Compose plugin is unavailable")

    evidence = tmp_path / "evidence.json"
    evidence.write_text('{"version":1,"gates":{}}', encoding="utf-8")
    evidence.chmod(0o400)
    marker_dir = tmp_path / "markers"
    marker_dir.mkdir()
    scripts_dir = ROOT / "scripts"
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    gid = os.getgid() if hasattr(os, "getgid") else 1000
    compose = tmp_path / "compose.yml"
    compose.write_text(
        f"""services:
  release-gate:
    image: python:3.12-alpine
    user: "{uid}:{gid}"
    command: ["python", "/app/scripts/saas_production_preflight.py"]
    environment:
      SAAS_RELEASE_EVIDENCE_FILE: /run/secrets/evidence.json
    volumes:
      - "{scripts_dir}:/app/scripts:ro"
      - "{evidence}:/run/secrets/evidence.json:ro"
    restart: "no"
  migration:
    image: python:3.12-alpine
    user: "{uid}:{gid}"
    command: ["python", "-c", "from pathlib import Path; Path('/markers/migration-ran').write_text('yes')"]
    volumes:
      - "{marker_dir}:/markers"
    depends_on:
      release-gate:
        condition: service_completed_successfully
    restart: "no"
  api:
    image: python:3.12-alpine
    user: "{uid}:{gid}"
    command: ["python", "-c", "from pathlib import Path; Path('/markers/api-ran').write_text('yes')"]
    volumes:
      - "{marker_dir}:/markers"
    depends_on:
      migration:
        condition: service_completed_successfully
    restart: "no"
""",
        encoding="utf-8",
    )
    project = f"phase9gate{os.getpid()}"
    base = ["docker", "compose", "-p", project, "-f", str(compose)]
    env = os.environ.copy()
    env.pop("SAAS_RELEASE_EVIDENCE_FILE", None)
    try:
        failed = subprocess.run(
            [*base, "up", "--no-build", "--abort-on-container-exit", "api"],
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            timeout=90,
            check=False,
        )
        assert failed.returncode != 0, failed.stdout + failed.stderr
        assert not (marker_dir / "migration-ran").exists()
        assert not (marker_dir / "api-ran").exists()

        evidence.chmod(0o600)
        evidence.write_text(json.dumps(_valid_evidence()), encoding="utf-8")
        evidence.chmod(0o400)
        passed = subprocess.run(
            [*base, "up", "--no-build", "--force-recreate", "--abort-on-container-exit", "api"],
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            timeout=90,
            check=False,
        )
        assert passed.returncode == 0, passed.stdout + passed.stderr
        assert (marker_dir / "migration-ran").read_text(encoding="utf-8") == "yes"
        assert (marker_dir / "api-ran").read_text(encoding="utf-8") == "yes"
    finally:
        subprocess.run(
            [*base, "down", "--volumes", "--remove-orphans"],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )



@pytest.mark.skipif(
    shutil.which("docker") is None,
    reason="Docker is required to validate the real production Compose file",
)
def test_real_production_compose_refuses_to_render_without_release_evidence():
    compose_file = ROOT / "docker-compose.saas.production.yml"
    source = compose_file.read_text(encoding="utf-8")
    required = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*):\?", source))
    assert "SAAS_RELEASE_EVIDENCE_FILE" in required

    env = os.environ.copy()
    env.pop("SAAS_RELEASE_EVIDENCE_FILE", None)
    for name in required - {"SAAS_RELEASE_EVIDENCE_FILE"}:
        env[name] = "ci-placeholder"

    result = subprocess.run(
        ["docker", "compose", "-f", str(compose_file), "config", "--quiet"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0, "production Compose accepted missing release evidence"
    assert "SAAS_RELEASE_EVIDENCE_FILE" in (result.stdout + result.stderr)



@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("status", "blocked", "status is not verified"),
        ("owner", "TODO", "owner is missing or a placeholder"),
        ("evidence_ref", "https://example.com/pending", "evidence reference is missing or a placeholder"),
        ("verified_at", None, "timestamp is in the future"),
        ("verified_at", "not-a-timestamp", "ISO-8601 UTC timestamp"),
        ("verified_at", "2026-11-29T12:00:00", "include a UTC timezone"),
        ("expires_at", "2000-01-01T00:00:00Z", "evidence has expired"),
        ("expires_at", "2020-01-01T00:00:00+03:00", "recorded in UTC"),
    ],
)
def test_gate_rejects_invalid_status_ownership_references_and_timestamps(
    tmp_path: Path, monkeypatch, field: str, value: str, expected: str
):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    document = _valid_evidence()
    first_gate = next(iter(document["gates"].values()))
    if value is None:
        value = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace("+00:00", "Z")
    first_gate[field] = value
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    path.chmod(0o400)
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(path))
    with pytest.raises(RuntimeError, match=expected):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )


def test_gate_rejects_missing_records_symlinks_directories_and_world_accessible_files(
    tmp_path: Path, monkeypatch
):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    valid = _valid_evidence()
    valid["gates"].pop(next(iter(valid["gates"])))
    path = tmp_path / "incomplete.json"
    path.write_text(json.dumps(valid), encoding="utf-8")
    path.chmod(0o400)
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(path))
    with pytest.raises(RuntimeError, match="missing evidence record"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    target = tmp_path / "target.json"
    target.write_text("{not-json", encoding="utf-8")
    target.chmod(0o400)
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(target))
    with pytest.raises(RuntimeError, match="not readable valid JSON"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    target.chmod(0o600)
    target.write_text(json.dumps(_valid_evidence()), encoding="utf-8")
    target.chmod(0o400)
    link = tmp_path / "evidence-link.json"
    link.symlink_to(target)
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(link))
    with pytest.raises(RuntimeError, match="non-symlink"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    directory = tmp_path / "evidence-dir"
    directory.mkdir()
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(directory))
    with pytest.raises(RuntimeError, match="regular, non-symlink"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    target.chmod(0o444)
    monkeypatch.setenv("SAAS_RELEASE_EVIDENCE_FILE", str(target))
    with pytest.raises(RuntimeError, match="world-accessible"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    target.chmod(0o000)
    with pytest.raises(RuntimeError, match="owner-readable"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )

    target.chmod(0o400)
    actual_uid = target.stat().st_uid
    monkeypatch.setattr("scripts.saas_production_preflight.os.geteuid", lambda: actual_uid + 1)
    with pytest.raises(RuntimeError, match="owned by the container user"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@db.example.invalid:5432/app", "test"
        )


@pytest.mark.parametrize(
    "service,script,url_var,name_var,db_name",
    MIGRATION_COMMANDS,
)
@pytest.mark.parametrize("mode", ["--apply", "--check"])
def test_all_six_migration_entrypoints_fail_before_database_connect_when_production_gate_is_missing(
    service: str, script: str, url_var: str, name_var: str, db_name: str, mode: str,
):
    """A direct script invocation must not bypass the gate, including --check."""
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env[url_var] = f"postgresql://migration:secret@127.0.0.1:5432/{db_name}"
    env[name_var] = db_name
    env.pop("SAAS_RELEASE_EVIDENCE_FILE", None)
    result = subprocess.run(
        [os.sys.executable, script, mode],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, f"{service} {mode} unexpectedly passed without release evidence"
    assert "SAAS_RELEASE_EVIDENCE_FILE is required" in combined, combined
    assert "connection refused" not in combined.lower(), combined
    assert "could not translate host name" not in combined.lower(), combined


@pytest.mark.parametrize(
    "service,script,url_var,name_var,db_name",
    MIGRATION_COMMANDS,
)
@pytest.mark.parametrize("failure", ["invalid-json", "expired-evidence"])
def test_all_six_migration_entrypoints_refuse_invalid_or_expired_release_evidence_before_connect(
    tmp_path: Path, monkeypatch, service: str, script: str, url_var: str,
    name_var: str, db_name: str, failure: str,
):
    env = os.environ.copy()
    env["APP_ENV"] = "production"
    env[url_var] = f"postgresql://migration:secret@127.0.0.1:5432/{db_name}"
    env[name_var] = db_name
    evidence = tmp_path / f"{service}-{failure}.json"
    if failure == "invalid-json":
        evidence.write_text("{not-json", encoding="utf-8")
    else:
        document = _valid_evidence()
        for item in document["gates"].values():
            item["expires_at"] = "2000-01-01T00:00:00Z"
        evidence.write_text(json.dumps(document), encoding="utf-8")
    evidence.chmod(0o400)
    env["SAAS_RELEASE_EVIDENCE_FILE"] = str(evidence)
    result = subprocess.run(
        [os.sys.executable, script, "--apply"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, combined
    expected = "not readable valid JSON" if failure == "invalid-json" else "evidence has expired"
    assert expected in combined, combined
    assert "connection refused" not in combined.lower(), combined


def test_local_migration_requires_an_explicit_nonproduction_environment(monkeypatch):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("MIGRATION_ALLOW_LOCAL_DATABASE", raising=False)
    monkeypatch.delenv("SAAS_RELEASE_EVIDENCE_FILE", raising=False)
    with pytest.raises(RuntimeError, match="APP_ENV must explicitly"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@127.0.0.1:5432/disposable", "test",
        )

    monkeypatch.setenv("APP_ENV", "development")
    with pytest.raises(RuntimeError, match="MIGRATION_ALLOW_LOCAL_DATABASE=true"):
        enforce_remote_migration_release_gate(
            "postgresql://migration:secret@127.0.0.1:5432/disposable", "test",
        )

    monkeypatch.setenv("MIGRATION_ALLOW_LOCAL_DATABASE", "true")
    enforce_remote_migration_release_gate(
        "postgresql://migration:secret@127.0.0.1:5432/disposable", "test",
    )


def test_libpq_service_file_indirection_cannot_hide_remote_migration_host(monkeypatch):
    from scripts.production_release_guard import enforce_remote_migration_release_gate

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("SAAS_RELEASE_EVIDENCE_FILE", raising=False)
    with pytest.raises(RuntimeError, match="SAAS_RELEASE_EVIDENCE_FILE is required"):
        enforce_remote_migration_release_gate(
            "service=production_migration", "test",
        )



def test_production_launch_stays_blocked_without_real_external_security_evidence():
    from scripts.saas_production_preflight import (
        REQUIRED_GATES,
        ReleaseGateError,
        validate_evidence,
    )

    required_external_security = (
        "public_dns_and_tls",
        "production_secrets_and_rotation",
        "hosting_firewall_and_network",
        "web_application_firewall_and_origin_lockdown",
        "independent_penetration_test",
    )
    assert set(required_external_security) <= set(REQUIRED_GATES)

    document = _valid_evidence()
    for gate in required_external_security:
        document["gates"][gate]["status"] = "blocked"

    with pytest.raises(ReleaseGateError) as captured:
        validate_evidence(document)
    message = str(captured.value)
    for gate in required_external_security:
        assert gate in message


def test_checked_in_production_evidence_template_is_fail_closed():
    template_path = ROOT / "docs/saas/PRODUCTION_RELEASE_EVIDENCE_TEMPLATE.json"
    document = json.loads(template_path.read_text(encoding="utf-8"))
    from scripts.saas_production_preflight import REQUIRED_GATES

    assert set(document["gates"]) == set(REQUIRED_GATES)
    assert all(document["gates"][name]["status"] == "blocked" for name in REQUIRED_GATES)
