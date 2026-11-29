from datetime import datetime, timedelta, timezone

import pytest

from scripts.saas_production_preflight import (
    REQUIRED_GATES,
    ReleaseGateError,
    _read_evidence_file,
    validate_evidence,
)


def evidence_document(now=None):
    current = now or datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    return {
        "version": 1,
        "gates": {
            name: {
                "status": "verified",
                "owner": "platform-operations",
                "evidence_ref": f"OPS-RELEASE-{index:03d}",
                "verified_at": (current - timedelta(hours=1)).isoformat(),
                "expires_at": (current + timedelta(days=30)).isoformat(),
            }
            for index, name in enumerate(REQUIRED_GATES, start=1)
        },
    }


def test_release_preflight_accepts_complete_fresh_owned_evidence():
    now = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    result = validate_evidence(evidence_document(now), now=now)
    assert len(result) == len(REQUIRED_GATES)
    assert {item.name for item in result} == set(REQUIRED_GATES)


@pytest.mark.parametrize("missing", REQUIRED_GATES)
def test_release_preflight_rejects_each_missing_gate(missing):
    document = evidence_document()
    del document["gates"][missing]
    with pytest.raises(ReleaseGateError, match="production release blocked"):
        validate_evidence(document)


def test_release_preflight_rejects_unverified_or_placeholder_evidence():
    document = evidence_document()
    document["gates"]["web_application_firewall_and_origin_lockdown"]["status"] = "pending"
    document["gates"]["independent_penetration_test"]["owner"] = "TBD"
    with pytest.raises(ReleaseGateError):
        validate_evidence(document)


def test_release_preflight_rejects_stale_evidence_and_future_verification():
    now = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    document = evidence_document(now)
    document["gates"]["public_dns_and_tls"]["expires_at"] = (now - timedelta(seconds=1)).isoformat()
    with pytest.raises(ReleaseGateError, match="expired"):
        validate_evidence(document, now=now)

    document = evidence_document(now)
    document["gates"]["public_dns_and_tls"]["verified_at"] = (now + timedelta(hours=1)).isoformat()
    with pytest.raises(ReleaseGateError, match="future"):
        validate_evidence(document, now=now)


def test_release_preflight_rejects_wrong_version_and_local_time_without_timezone():
    with pytest.raises(ReleaseGateError, match="version=1"):
        validate_evidence({"version": 2, "gates": {}})
    document = evidence_document()
    document["gates"]["privacy_and_legal_review"]["verified_at"] = "2026-11-29T10:00:00"
    with pytest.raises(ReleaseGateError, match="UTC timezone"):
        validate_evidence(document)


def test_release_gate_file_must_be_private_regular_and_non_symlink(tmp_path):
    path = tmp_path / "release-evidence.json"
    path.write_text('{"version":1,"gates":{}}', encoding="utf-8")
    path.chmod(0o440)
    assert _read_evidence_file(path)["version"] == 1

    alias = tmp_path / "release-evidence-link.json"
    alias.symlink_to(path)
    with pytest.raises(ReleaseGateError, match="non-symlink"):
        _read_evidence_file(alias)

    path.chmod(0o644)
    with pytest.raises(ReleaseGateError, match="world-accessible"):
        _read_evidence_file(path)



def test_release_preflight_requires_distributed_redis_evidence_separately_from_waf():
    document = evidence_document()
    del document["gates"]["distributed_rate_limit_redis_acl_and_replica_tests"]
    with pytest.raises(ReleaseGateError, match="distributed_rate_limit_redis_acl_and_replica_tests"):
        validate_evidence(document)

    document = evidence_document()
    del document["gates"]["web_application_firewall_and_origin_lockdown"]
    with pytest.raises(ReleaseGateError, match="web_application_firewall_and_origin_lockdown"):
        validate_evidence(document)
