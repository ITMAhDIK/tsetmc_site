"""Regression coverage for date-scoped duplicate-holder reconciliation.

The fallback is intentionally narrower than name/share-count deduplication:
only one unlinked on-date ID and one stable source ID with identical
same-date shares/name may pair, and sub-majority pairs are accepted only
when the complete set explains the full ownership excess.
"""
import sqlite3

from server import _build_dedup_twins
from site_api.ownership_service import resolve_date_rows


INS = "TEST-INS"
DAY = "2026-12-08"
TOTAL = 1000


def _row(scheme, sid, shares, name="شخص حقیقی", status=None):
    if status is None:
        status = (
            "unlinked_record_id"
            if scheme == "ondate_share_id"
            else "source_id"
        )
    return {
        "id_scheme": scheme,
        "shareholder_id": sid,
        "shareholder_name": name,
        "name_key": name,
        "shareholder_type": "individual" if name == "شخص حقیقی" else "legal",
        "shares": shares,
        "ownership_percent_reported": None,
        "ownership_percent_calculated": None,
        "shares_change": 0,
        "price": None,
        "market_value": None,
        "valuation_status": None,
        "identity_status": status,
        "entry_status": "existing",
    }


def _resolve(rows, total=TOTAL):
    live = sqlite3.connect(":memory:")
    live.row_factory = sqlite3.Row
    live.executescript(
        """
        CREATE TABLE shareholder_id_xref (
            ins_code TEXT, source_scheme TEXT, source_id INTEGER,
            canonical_scheme TEXT, canonical_id INTEGER, status TEXT
        );
        CREATE TABLE company_daily (
            ins_code TEXT, date TEXT, total_company_shares INTEGER
        );
        CREATE TABLE shareholder_holdings (
            ins_code TEXT, date TEXT, total_company_shares INTEGER
        );
        """
    )
    live.execute(
        "INSERT INTO company_daily VALUES (?, ?, ?)",
        (INS, DAY, total),
    )
    try:
        return resolve_date_rows(live, INS, DAY, rows)
    finally:
        live.close()


def _sql_twins(rows, total=TOTAL):
    sidecar = sqlite3.connect(":memory:")
    sidecar.executescript(
        """
        CREATE TEMP TABLE tmp_dedup_quant (
            ins_code TEXT, date TEXT, id_scheme TEXT,
            shareholder_id INTEGER, canon_scheme TEXT,
            canon_id INTEGER, shares INTEGER, nm TEXT, ist TEXT
        );
        CREATE TEMP TABLE tmp_dedup_totals (
            ins_code TEXT, date TEXT, total_shares INTEGER
        );
        """
    )
    sidecar.execute(
        "INSERT INTO tmp_dedup_totals VALUES (?, ?, ?)",
        (INS, DAY, total),
    )
    for r in rows:
        sidecar.execute(
            """
            INSERT INTO tmp_dedup_quant
                (ins_code, date, id_scheme, shareholder_id,
                 canon_scheme, canon_id, shares, nm, ist)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                INS, DAY, r["id_scheme"], r["shareholder_id"],
                r["id_scheme"], r["shareholder_id"], r["shares"],
                r["name_key"], r["identity_status"],
            ),
        )
    try:
        _build_dedup_twins(sidecar)
        return sidecar.execute(
            "SELECT ondate_id, share_id FROM tmp_dedup_twins "
            "ORDER BY ondate_id, share_id"
        ).fetchall()
    finally:
        sidecar.close()


def _two_exact_pairs():
    return [
        _row("ondate_share_id", 1, 240),
        _row("share_id", 101, 240),
        _row("ondate_share_id", 2, 239),
        _row("share_id", 102, 239),
        _row("share_id", 103, 521, "شرکت نمونه"),
    ]


def test_python_resolver_merges_unique_submajority_pairs_when_they_explain_over_100():
    groups = _resolve(_two_exact_pairs())

    assert len(groups) == 3
    assert sum(g["shares"] for g in groups) == TOTAL
    by_shares = {g["shares"]: g for g in groups}
    assert by_shares[240]["group_key"] == "share_id:101"
    assert by_shares[240]["merged_count"] == 2
    assert by_shares[240]["basis"] == "over100_exact_pair"
    assert by_shares[239]["group_key"] == "share_id:102"
    assert by_shares[239]["merged_count"] == 2
    assert by_shares[239]["basis"] == "over100_exact_pair"
    assert not any(g["unresolved"] for g in groups)


def test_python_resolver_does_not_merge_when_exact_pairs_cannot_explain_the_excess():
    rows = [
        _row("ondate_share_id", 1, 240),
        _row("share_id", 101, 240),
        _row("share_id", 103, 800, "شرکت نمونه"),
    ]
    groups = _resolve(rows)

    assert sum(g["shares"] for g in groups) == 1280
    assert len(groups) == 3
    assert all(g["unresolved"] for g in groups if g["shares"] == 240)


def test_python_resolver_keeps_ambiguous_same_amount_people_separate():
    rows = [
        _row("ondate_share_id", 1, 240),
        _row("ondate_share_id", 2, 240),
        _row("share_id", 101, 240),
        _row("share_id", 102, 240),
        _row("share_id", 103, 100, "شرکت نمونه"),
    ]
    groups = _resolve(rows)

    assert sum(g["shares"] for g in groups) == 1060
    assert len(groups) == 5
    assert sum(1 for g in groups if g["unresolved"]) == 4


def test_python_resolver_keeps_submajority_pair_when_total_is_not_over_100():
    rows = [
        _row("ondate_share_id", 1, 240),
        _row("share_id", 101, 240),
        _row("share_id", 103, 360, "شرکت نمونه"),
    ]
    groups = _resolve(rows)

    assert sum(g["shares"] for g in groups) == 840
    assert len(groups) == 3
    assert all(g["merged_count"] == 1 for g in groups)
    assert all(g["unresolved"] for g in groups if g["shares"] == 240)


def test_python_resolver_preserves_existing_strict_majority_rule():
    rows = [
        _row("ondate_share_id", 1, 600),
        _row("share_id", 101, 600),
        _row("share_id", 103, 500, "شرکت نمونه"),
    ]
    groups = _resolve(rows)

    paired = next(g for g in groups if g["shares"] == 600)
    assert paired["merged_count"] == 2
    assert paired["basis"] == "majority_twin"


def test_python_resolver_does_not_override_an_explicit_ambiguous_identity():
    rows = [
        _row("ondate_share_id", 1, 240, status="ambiguous_not_linked"),
        _row("share_id", 101, 240),
        _row("share_id", 103, 800, "شرکت نمونه"),
    ]
    groups = _resolve(rows)

    assert sum(g["shares"] for g in groups) == 1280
    assert len(groups) == 3
    assert all(g["merged_count"] == 1 for g in groups)


def test_python_and_sql_resolvers_do_not_merge_when_name_key_is_empty():
    rows = [
        _row("ondate_share_id", 1, 240, ""),
        _row("share_id", 101, 240, ""),
        _row("share_id", 103, 800, "شرکت نمونه"),
    ]
    groups = _resolve(rows)
    assert sum(g["shares"] for g in groups) == 1280
    assert all(g["merged_count"] == 1 for g in groups)
    assert _sql_twins(rows) == []


def test_sql_daily_resolver_merges_the_same_unique_pairs():
    pairs = _sql_twins(_two_exact_pairs())
    assert [(r[0], r[1]) for r in pairs] == [(1, 101), (2, 102)]


def test_sql_daily_resolver_rejects_ambiguous_equal_share_candidates():
    rows = [
        _row("ondate_share_id", 1, 240),
        _row("ondate_share_id", 2, 240),
        _row("share_id", 101, 240),
        _row("share_id", 102, 240),
        _row("share_id", 103, 100, "شرکت نمونه"),
    ]
    assert _sql_twins(rows) == []


def test_sql_daily_resolver_requires_pairs_to_explain_the_full_excess():
    rows = [
        _row("ondate_share_id", 1, 240),
        _row("share_id", 101, 240),
        _row("share_id", 103, 800, "شرکت نمونه"),
    ]
    assert _sql_twins(rows) == []


def test_sql_daily_resolver_keeps_majority_pair_even_if_other_excess_remains():
    rows = [
        _row("ondate_share_id", 1, 600),
        _row("share_id", 101, 600),
        _row("share_id", 103, 500, "شرکت نمونه"),
    ]
    pairs = _sql_twins(rows)
    assert [(r[0], r[1]) for r in pairs] == [(1, 101)]
