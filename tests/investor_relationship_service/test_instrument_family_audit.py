import sqlite3

from tools.audit_instrument_family_candidates import audit_instrument_family_candidates


def _db(path):
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE equity_universe(
                ins_code TEXT, symbol TEXT, market TEXT, kind TEXT, decision TEXT
            );
            CREATE TABLE companies(
                ins_code TEXT, cisin TEXT
            );
            """
        )
        conn.executemany(
            "INSERT INTO equity_universe VALUES(?,?,?,?,?)",
            [
                ("A", "A", "TSE", "ordinary_equity", "eligible"),
                ("B", "B", "IFB", "ordinary_equity", "eligible"),
                ("C", "C", "IFB_BASE", "ordinary_equity", "eligible"),
                ("OPT", "OPT", "TSE", "call_option", "excluded"),
                ("FUND", "FUND", "TSE", "investment_fund", "excluded"),
            ],
        )
        conn.executemany(
            "INSERT INTO companies VALUES(?,?)",
            [
                ("A", "CISIN-X"),
                ("B", "CISIN-X"),
                ("C", "CISIN-Y"),
                ("OPT", "CISIN-X"),
                ("FUND", "CISIN-X"),
            ],
        )
        conn.commit()


def test_cisin_group_is_review_candidate_only_and_filters_non_equity(tmp_path):
    source = tmp_path / "source.sqlite"
    _db(source)

    report = audit_instrument_family_candidates(source)

    assert report["status"] == "completed"
    assert report["candidate_group_count"] == 1
    assert report["approved_family_count"] == 0
    candidate = report["candidate_groups"][0]
    assert candidate["candidate_id"] == "cisin:CISIN-X"
    assert candidate["status"] == "not_approved"
    assert candidate["review_required"] is True
    assert [item["ins_code"] for item in candidate["ins_codes"]] == ["A", "B"]
    assert report["approved_families"] == []


def test_audit_fails_soft_when_cisin_schema_is_unavailable(tmp_path):
    source = tmp_path / "source.sqlite"
    with sqlite3.connect(source) as conn:
        conn.execute(
            """
            CREATE TABLE equity_universe(
                ins_code TEXT, market TEXT, kind TEXT, decision TEXT
            )
            """
        )
        conn.execute("CREATE TABLE companies(ins_code TEXT)")
        conn.commit()

    report = audit_instrument_family_candidates(source)

    assert report["status"] == "schema_unavailable"
    assert report["candidate_groups"] == []
    assert report["approved_families"] == []


def test_candidate_audit_does_not_mutate_source_schema_or_rows(tmp_path):
    source = tmp_path / "source.sqlite"
    _db(source)
    with sqlite3.connect(source) as conn:
        before = (
            conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM equity_universe").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
        )

    audit_instrument_family_candidates(source)

    with sqlite3.connect(source) as conn:
        after = (
            conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM equity_universe").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
        )
    assert before == after
