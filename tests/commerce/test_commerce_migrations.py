import pytest

from commerce_service.payments.domain import PaymentNotConfigured
from commerce_service.payments.gateways import get_gateway
from scripts.manage_commerce_migrations import (
    MigrationError, _validate_history, load_migrations, validate_connection_tls,
)
from scripts.migrate_saas_commerce import (
    SOURCE_TABLES, USER_ID_QUERY, _backfill_payment_order_durations,
    _validate_reconciliation_notes,
)


def test_commerce_migrations_are_ordered_and_unique():
    migrations = load_migrations()
    versions = [item[0] for item in migrations]
    assert versions == sorted(versions)
    assert len(versions) == len(set(versions))
    assert versions[0] == "001_commerce_core"


def test_commerce_migration_history_rejects_checksum_drift_and_unknown_versions():
    items = [
        ("001_commerce_core", "a" * 64, "SELECT 1;"),
        ("002_add_feature", "b" * 64, "SELECT 2;"),
    ]
    assert _validate_history(items, {"001_commerce_core": "a" * 64}) == [items[1]]
    try:
        _validate_history(items, {"001_commerce_core": "c" * 64})
    except MigrationError as exc:
        assert "changed after application" in str(exc)
    else:
        raise AssertionError("checksum drift must be rejected")
    try:
        _validate_history(items, {"099_unknown": "d" * 64})
    except MigrationError as exc:
        assert "unknown migration versions" in str(exc)
    else:
        raise AssertionError("unknown applied versions must be rejected")


def test_commerce_remote_migrations_require_hostname_verified_tls():
    validate_connection_tls("postgresql://local@localhost:5432/tloomberg_commerce")
    try:
        validate_connection_tls("postgresql://migrator@db.example:5432/tloomberg_commerce")
    except MigrationError as exc:
        assert "sslmode=verify-full" in str(exc)
    else:
        raise AssertionError("remote connection without verify-full must be rejected")
    validate_connection_tls(
        "postgresql://migrator@db.example:5432/tloomberg_commerce?sslmode=verify-full"
    )


def test_payment_provider_adapters_remain_disabled_until_official_contract():
    try:
        get_gateway("digipay").initiate(None)
    except PaymentNotConfigured:
        pass
    else:
        raise AssertionError("provider adapter must fail closed without merchant contract")



def test_legacy_commerce_cutover_snapshots_plan_duration_from_source_catalogue():
    plan_id = "plan-monthly"
    rows = {
        "plans": [{"id": plan_id, "duration_days": 30}],
        "payment_orders": [{"id": "order-1", "plan_id": plan_id}],
    }
    _backfill_payment_order_durations(rows)
    assert rows["payment_orders"][0]["plan_duration_days"] == 30


def test_legacy_commerce_cutover_rejects_orders_without_a_source_plan_term():
    rows = {
        "plans": [{"id": "plan-monthly", "duration_days": 0}],
        "payment_orders": [{"id": "order-1", "plan_id": "plan-monthly"}],
    }
    with pytest.raises(RuntimeError, match="positive plan duration"):
        _backfill_payment_order_durations(rows)

def test_reconciliation_notes_are_included_in_commerce_cutover_and_actor_is_projected():
    assert SOURCE_TABLES["payment_reconciliation_notes"] == (
        "id", "order_id", "actor_user_id", "observed_status", "note",
        "idempotency_key", "created_at",
    )
    assert "UNION SELECT actor_user_id FROM payment_reconciliation_notes" in USER_ID_QUERY


def test_legacy_reconciliation_notes_are_validated_before_commerce_import():
    _validate_reconciliation_notes({
        "payment_reconciliation_notes": [{
            "id": "note-1",
            "observed_status": "paid",
            "note": "Gateway status reconciled",
        }]
    })
    with pytest.raises(RuntimeError, match="unsupported reconciliation status"):
        _validate_reconciliation_notes({
            "payment_reconciliation_notes": [{
                "id": "note-2", "observed_status": "unknown", "note": "Valid note"
            }]
        })
    with pytest.raises(RuntimeError, match="invalid reconciliation note text"):
        _validate_reconciliation_notes({
            "payment_reconciliation_notes": [{
                "id": "note-3", "observed_status": "paid", "note": "  "
            }]
        })


def test_commerce_wallet_balance_guard_migration_is_ordered_and_database_enforced():
    from pathlib import Path

    migrations = load_migrations()
    versions = [item[0] for item in migrations]
    assert "004_wallet_balance_guard" in versions
    assert versions.index("004_wallet_balance_guard") < versions.index("005_payment_attempt_single_unresolved")
    assert versions.index("005_payment_attempt_single_unresolved") == len(versions) - 1
    source = (
        Path(__file__).resolve().parents[2]
        / "commerce_service" / "schema" / "004_wallet_balance_guard.sql"
    ).read_text(encoding="utf-8")
    assert "FOR UPDATE" in source
    assert "reserved_cash" in source
    assert "trg_commerce_wallet_balance_guard" in source
    assert "uq_commerce_withdrawal_ledger_reference" in source
    assert "uq_commerce_purchase_ledger_reference_bucket" in source
    assert "wallet migration blocked" in source


def test_payment_attempt_migration_enforces_one_unresolved_provider_attempt_per_order():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "commerce_service" / "schema" / "005_payment_attempt_single_unresolved.sql"
    ).read_text(encoding="utf-8")
    assert "uq_commerce_one_unresolved_payment_attempt" in source
    assert "'initiated','pending','verified'" in source
    assert "'PaymentNotConfigured','ProviderConfirmedFailure'" in source
    assert "multiple unresolved provider attempts" in source
