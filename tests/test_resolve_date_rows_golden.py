"""Step 7 golden tests for ``site_api.ownership_service.resolve_date_rows``.

Written BEFORE refactoring the function. They pin its rules with a real SQLite connection and hand-computed
expectations: xref canonical grouping, total-shares resolution, representative selection, provable-majority
twin merging, the "unresolved" flag, percentages, ordering and the exact output shape.

Complements tests/test_v7_representative_tie_break.py (5 tests on the representative tie-break).

Fixture limitation: the source database DDL is external to this repository. The three tables below carry
only the columns the function reads. Where behaviour looks odd it is pinned as-is and the test says so.
"""
from __future__ import annotations

import copy
import itertools
import random
import sqlite3

import pytest

from site_api.ownership_service import resolve_date_rows

INS, DATE = "INS1", "2026-11-20"
NO_ROW = object()

DDL = """
CREATE TABLE shareholder_id_xref (
    ins_code TEXT, source_scheme TEXT, source_id INTEGER,
    canonical_scheme TEXT, canonical_id INTEGER, status TEXT);
CREATE TABLE company_daily (ins_code TEXT, date TEXT, total_company_shares INTEGER);
CREATE TABLE shareholder_holdings (ins_code TEXT, date TEXT, total_company_shares INTEGER);
"""
OUTPUT_KEYS = {
    "group_key", "members", "merged_count", "shareholder_name", "shareholder_type", "shares",
    "ownership_percent", "identity_status", "basis", "unresolved", "total_shares", "shares_change", "price",
    "market_value", "valuation_status", "entry_status", "ownership_percent_reported"}


def make_live(*, daily_total=10_000, xref=(), holdings=(), daily_date=DATE):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    if daily_total is not NO_ROW:
        conn.execute("INSERT INTO company_daily VALUES (?,?,?)", (INS, daily_date, daily_total))
    conn.executemany("INSERT INTO shareholder_id_xref VALUES (?,?,?,?,?,?)", xref)
    conn.executemany("INSERT INTO shareholder_holdings VALUES (?,?,?)", holdings)
    return conn


def row(scheme="share_id", sid=1, shares=1000, name="n", **over):
    base = {
        "id_scheme": scheme, "shareholder_id": sid, "shares": shares, "shareholder_name": name,
        "name_key": name, "shareholder_type": "T", "identity_status": "source_id", "shares_change": 0,
        "price": 10, "market_value": 100, "valuation_status": "ok", "entry_status": "existing",
        "ownership_percent_reported": 1.0, "ownership_percent_calculated": 1.0}
    base.update(over)
    return base


def resolve(rows, **live_kwargs):
    conn = make_live(**live_kwargs)
    try:
        return resolve_date_rows(conn, INS, DATE, rows)
    finally:
        conn.close()


def by_key(groups):
    return {g["group_key"]: g for g in groups}


def link(source_scheme, source_id, canonical_id, status="verified_same_source_row", canonical_scheme="canon"):
    return (INS, source_scheme, source_id, canonical_scheme, canonical_id, status)


# ============================================================================================
# 1. trivial input and exact output shape
# ============================================================================================
def test_empty_rows_return_an_empty_list_without_touching_the_database():
    assert resolve_date_rows(None, INS, DATE, []) == []     # a None connection would raise if it were used


def test_exact_output_for_a_single_unlinked_row():
    rows = [row("holder_id", 7, 2500, name="شرکت الف", shareholder_type="حقوقی", shares_change=5, price=11,
                market_value=27500, valuation_status="ok", entry_status="new", ownership_percent_reported=25.0)]

    assert resolve(rows) == [{
        "group_key": "holder_id:7", "members": [{"id_scheme": "holder_id", "shareholder_id": 7}],
        "merged_count": 1, "shareholder_name": "شرکت الف", "shareholder_type": "حقوقی", "shares": 2500,
        "ownership_percent": 25.0, "identity_status": "source_id", "basis": "single", "unresolved": False,
        "total_shares": 10_000, "shares_change": 5, "price": 11, "market_value": 27500,
        "valuation_status": "ok", "entry_status": "new", "ownership_percent_reported": 25.0}]


def test_output_has_exactly_the_documented_keys_and_input_rows_are_not_mutated():
    rows = [row(sid=1), row(sid=2, shares=500, name="m")]
    snapshot = copy.deepcopy(rows)

    out = resolve(rows)

    assert all(set(g) == OUTPUT_KEYS for g in out)
    assert rows == snapshot
    assert all(set(m) == {"id_scheme", "shareholder_id"} for g in out for m in g["members"])


def test_a_missing_or_empty_name_is_reported_as_unknown_in_persian():
    out = by_key(resolve([row(sid=1, name=None), row(sid=2, name="", shares=900)]))
    assert out["share_id:1"]["shareholder_name"] == "نامشخص"
    assert out["share_id:2"]["shareholder_name"] == "نامشخص"


# ============================================================================================
# 2. total shares resolution and percentages
# ============================================================================================
@pytest.mark.parametrize("kwargs,expected_total", [
    ({"daily_total": 10_000, "holdings": [(INS, DATE, 99_999)]}, 10_000),   # daily wins over holdings
    ({"daily_total": 0, "holdings": [(INS, DATE, 5_000)]}, 5_000),          # zero -> fallback
    ({"daily_total": -5, "holdings": [(INS, DATE, 5_000)]}, 5_000),         # negative -> fallback
    ({"daily_total": None, "holdings": [(INS, DATE, 5_000)]}, 5_000),       # NULL -> fallback
    ({"daily_total": NO_ROW, "holdings": [(INS, DATE, 3_000), (INS, DATE, 8_000)]}, 8_000),   # MAX
    ({"daily_total": NO_ROW, "holdings": [("OTHER", DATE, 9_000), (INS, "2026-11-19", 9_000)]}, None),
    ({"daily_total": NO_ROW, "holdings": []}, None),                        # nothing anywhere
    ({"daily_total": 0, "holdings": []}, None),
    ({"daily_total": 7_000, "daily_date": "2026-11-19", "holdings": [(INS, DATE, 4_000)]}, 4_000),
])
def test_total_shares_resolution(kwargs, expected_total):
    out = resolve([row(shares=1000)], **kwargs)
    assert out[0]["total_shares"] == expected_total
    assert out[0]["ownership_percent"] == (
        None if expected_total is None else round(1000 * 100.0 / expected_total, 6))


def test_the_date_is_used_as_given_without_normalisation():
    # Pinned as-is: a compact date does not match the dashed one stored in company_daily.
    conn = make_live(daily_total=10_000, holdings=[(INS, "20261120", 4_000)])
    out = resolve_date_rows(conn, INS, "20261120", [row(shares=1000)])
    assert out[0]["total_shares"] == 4_000          # fell back to holdings, daily row was not found


@pytest.mark.parametrize("shares,total,expected", [
    (1, 3, 33.333333), (2, 3, 66.666667), (1, 7, 14.285714), (0, 10, 0.0), (5, 10_000_000, 5e-05),
    (10_000, 10_000, 100.0), (15_000, 10_000, 150.0),       # over 100% is reported, not clamped
])
def test_percentage_is_rounded_to_six_decimals(shares, total, expected):
    assert resolve([row(shares=shares)], daily_total=total)[0]["ownership_percent"] == expected


def test_a_holder_without_shares_has_no_percentage_and_sorts_last():
    out = resolve([row(sid=1, shares=None), row(sid=2, shares=100)])
    assert [g["group_key"] for g in out] == ["share_id:2", "share_id:1"]
    assert out[1]["shares"] is None and out[1]["ownership_percent"] is None


# ============================================================================================
# 3. canonical grouping through the xref table
# ============================================================================================
def test_linked_rows_collapse_into_one_group_keyed_by_the_canonical_identity():
    xref = [link("holder_id", 11, 99), link("share_id", 22, 99, "inferred_exact_match")]
    rows = [row("holder_id", 11, 3000), row("share_id", 22, 5000)]

    [group] = resolve(rows, xref=xref)

    assert group["group_key"] == "canon:99"
    assert group["members"] == [{"id_scheme": "holder_id", "shareholder_id": 11},
                                {"id_scheme": "share_id", "shareholder_id": 22}]
    assert group["merged_count"] == 2
    assert group["shares"] == 5000                  # the largest member, not the sum
    assert group["ownership_percent"] == 50.0


def test_basis_follows_the_first_linked_row_so_it_depends_on_row_order():
    xref = [link("holder_id", 11, 99, "verified_same_source_row"), link("share_id", 22, 99, "inferred_exact_match")]
    forward = resolve([row("holder_id", 11), row("share_id", 22)], xref=xref)[0]["basis"]
    reverse = resolve([row("share_id", 22), row("holder_id", 11)], xref=xref)[0]["basis"]
    assert (forward, reverse) == ("verified", "inferred")      # pinned as-is: first row wins


@pytest.mark.parametrize("status", ["rejected", "unresolved", "review", "pending", "", None])
def test_only_verified_and_inferred_links_are_used(status):
    out = resolve([row("holder_id", 11), row("share_id", 22, shares=900)],
                  xref=[link("holder_id", 11, 99, status), link("share_id", 22, 99, status)])
    assert sorted(g["group_key"] for g in out) == ["holder_id:11", "share_id:22"]
    assert all(g["basis"] == "single" for g in out)


def test_links_of_another_instrument_are_ignored():
    other = ("OTHER", "holder_id", 11, "canon", 99, "verified_same_source_row")
    out = resolve([row("holder_id", 11)], xref=[other])
    assert out[0]["group_key"] == "holder_id:11" and out[0]["basis"] == "single"


def test_an_unlinked_row_whose_own_id_is_the_canonical_key_joins_that_group():
    xref = [link("holder_id", 11, 99)]
    linked, unlinked = row("holder_id", 11, 100), row("canon", 99, 300)
    forward = resolve([unlinked, linked], xref=xref)
    reverse = resolve([linked, unlinked], xref=xref)
    assert [g["group_key"] for g in forward] == ["canon:99"] == [g["group_key"] for g in reverse]
    assert forward[0]["merged_count"] == 2
    assert forward[0]["basis"] == reverse[0]["basis"] == "verified"    # upgraded from "single" either way


def test_duplicate_source_pairs_do_not_break_the_xref_lookup():
    xref = [link("holder_id", 11, 99)]
    [group] = resolve([row("holder_id", 11, 100), row("holder_id", 11, 200)], xref=xref)
    assert group["merged_count"] == 2 and group["shares"] == 200


# ============================================================================================
# 4. representative selection (the displayed identity / valuation fields)
# ============================================================================================
def linked_pair(first, second, status_first="verified_same_source_row", status_second="verified_same_source_row"):
    xref = [link("holder_id", 11, 99, status_first), link("share_id", 22, 99, status_second)]
    return [first, second], xref


@pytest.mark.parametrize("winner_status,loser_status", [
    ("verified_same_source_row", "inferred_exact_match"), ("inferred_exact_match", "source_id"),
    ("source_id", "unlinked_record_id"), ("unlinked_record_id", "something_else"),
    ("ambiguous_not_linked", None),
])
def test_the_better_identity_tier_wins_whatever_the_other_fields_say(winner_status, loser_status):
    strong = row("holder_id", 11, name="a", price=1, identity_status=winner_status)
    weak = row("share_id", 22, name="z", price=999, identity_status=loser_status)
    for ordered in ([strong, weak], [weak, strong]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert (group["identity_status"], group["shareholder_name"], group["price"]) == (winner_status, "a", 1)


def test_unlinked_record_id_and_ambiguous_not_linked_share_the_same_rank_so_the_first_row_stays():
    first = row("holder_id", 11, identity_status="unlinked_record_id")
    second = row("share_id", 22, identity_status="ambiguous_not_linked")
    for ordered in ([first, second], [second, first]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert group["identity_status"] == ordered[0]["identity_status"]     # equal rank and equal key: no swap


def test_equal_tier_prefers_the_greater_name_key_before_any_other_field():
    low = row("holder_id", 11, name="a", price=999)
    high = row("share_id", 22, name="b", price=1)
    for ordered in ([low, high], [high, low]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert (group["shareholder_name"], group["price"]) == ("b", 1)


@pytest.mark.parametrize("field,low,high", [
    ("shareholder_name", "a", "b"), ("shareholder_type", "a", "b"), ("shares_change", 1, 2),
    ("price", 1, 2), ("market_value", 1, 2), ("valuation_status", "a", "b"), ("entry_status", "a", "b"),
    ("ownership_percent_reported", 1.0, 2.0), ("ownership_percent_calculated", 1.0, 2.0),
])
def test_each_display_field_breaks_ties_in_both_row_orders(field, low, high):
    def make(scheme, sid, value):
        if field == "shareholder_name":                      # equal name_key, different display name
            return row(scheme, sid, name=value, name_key="same")
        return row(scheme, sid, name="same", **{field: value})

    xref = [link("holder_id", 11, 99), link("share_id", 22, 99)]
    a, b = make("holder_id", 11, low), make("share_id", 22, high)
    for ordered in ([a, b], [b, a]):
        [group] = resolve(ordered, xref=xref)
        assert group["merged_count"] == 2
        if field != "ownership_percent_calculated":          # compared, but never part of the output
            assert group[field] == high


def test_field_precedence_in_the_tie_break_is_name_then_text_fields_then_numbers():
    # row b has the greater shares_change, row a the greater price: shares_change is compared first.
    a = row("holder_id", 11, shares_change=1, price=900)
    b = row("share_id", 22, shares_change=2, price=1)
    for ordered in ([a, b], [b, a]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert (group["shares_change"], group["price"]) == (2, 1)


@pytest.mark.parametrize("worse,better", [
    (None, ""), (None, "x"), ("", "a"),                     # text: NULL < empty < any text
])
def test_text_fields_sort_null_below_empty_string(worse, better):
    a, b = row("holder_id", 11, shareholder_type=worse), row("share_id", 22, shareholder_type=better)
    for ordered in ([a, b], [b, a]):
        assert resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])[0][
            "shareholder_type"] == better


@pytest.mark.parametrize("worse,better", [
    (None, "abc"), ("abc", 0), ("abc", "-5"), (9, "10"), (99, "1e2"), (-10, -2), (None, 0),
    ("Infinity", "NaN"),       # non-finite values are "malformed": compared as strings, "NaN" > "Infinity"
])
def test_numeric_fields_sort_null_then_malformed_then_numbers(worse, better):
    a, b = row("holder_id", 11, shares_change=worse), row("share_id", 22, shares_change=better)
    for ordered in ([a, b], [b, a]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert group["shares_change"] == better


def test_numerically_equal_values_fall_through_to_the_next_field():
    a = row("holder_id", 11, shares_change="1.50", price=1)
    b = row("share_id", 22, shares_change=1.5, price=2)
    for ordered in ([a, b], [b, a]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert group["price"] == 2


def test_a_null_name_key_counts_as_an_empty_string():
    a = row("holder_id", 11, name="x", name_key=None, price=1)
    b = row("share_id", 22, name="x", name_key="", price=2)
    for ordered in ([a, b], [b, a]):
        [group] = resolve(ordered, xref=[link("holder_id", 11, 99), link("share_id", 22, 99)])
        assert group["price"] == 2           # equal keys, so the numeric tie-break decides


def test_representative_fields_do_not_depend_on_row_order_for_many_distinct_rows():
    rows = [row("s%d" % i, i, shares_change=i % 3, price=(i * 7) % 5, name="n%d" % (i % 2),
                shareholder_type="t%d" % (i % 4)) for i in range(1, 6)]
    xref = [link("s%d" % i, i, 99) for i in range(1, 6)]
    reference = None
    for permutation in itertools.permutations(rows):
        [group] = resolve(list(permutation), xref=xref)
        fields = {k: v for k, v in group.items() if k != "members"}
        reference = reference or fields
        assert fields == reference


# ============================================================================================
# 5. provable-majority twins
# ============================================================================================
def twin_rows(shares=6000, name="n", **over):
    return [row("ondate_share_id", 1, shares, name=name, price=111, **over),
            row("share_id", 2, shares, name=name, price=222, **over)]


def test_a_provable_majority_twin_pair_collapses_onto_the_share_id_side():
    [group] = resolve(twin_rows())

    assert group["group_key"] == "share_id:2"
    assert group["members"] == [{"id_scheme": "share_id", "shareholder_id": 2},
                                {"id_scheme": "ondate_share_id", "shareholder_id": 1}]   # share side first
    assert (group["merged_count"], group["basis"], group["unresolved"]) == (2, "majority_twin", False)
    assert (group["shares"], group["ownership_percent"], group["price"]) == (6000, 60.0, 222)


def test_twin_merging_ignores_the_input_row_order_and_keeps_the_share_side_representative():
    rows = [row("ondate_share_id", 1, 6000, price=999), row("share_id", 2, 6000, price=1)]
    for ordered in (rows, rows[::-1]):
        [group] = resolve(ordered)
        assert group["price"] == 1 and group["members"][0]["id_scheme"] == "share_id"
        # pinned as-is: the representative is NOT re-evaluated after the merge, although the
        # ondate row would win a representative tie-break (price 999 > 1).


@pytest.mark.parametrize("shares,live_kwargs,merged", [
    (5001, {"daily_total": 10_000}, True),
    (5000, {"daily_total": 10_000}, False),                  # strict majority: exactly half is not enough
    (4999, {"daily_total": 10_000}, False),
    (6000, {"daily_total": NO_ROW}, False),                  # total unknown
    (6000, {"daily_total": NO_ROW, "holdings": [(INS, DATE, 0)]}, False),    # total is zero
])
def test_twins_require_a_strict_majority_of_a_known_total(shares, live_kwargs, merged):
    assert len(resolve(twin_rows(shares), **live_kwargs)) == (1 if merged else 2)


def test_unmerged_equal_halves_are_flagged_unresolved_instead():
    out = resolve(twin_rows(5000))
    assert [g["unresolved"] for g in out] == [True, True]


@pytest.mark.parametrize("rows", [
    [row("ondate_share_id", 1, 6000), row("ondate_share_id", 3, 6000), row("share_id", 2, 6000)],   # 2 ondate
    [row("ondate_share_id", 1, 6000), row("share_id", 2, 6000), row("share_id", 3, 6000)],          # 2 share
    [row("ondate_share_id", 1, 6000)],                                                                # no share side
    [row("share_id", 2, 6000)],                                                                       # no ondate side
    [row("ondate_share_id", 1, 6000, name="a"), row("share_id", 2, 6000, name="b")],                 # names differ
    [row("ondate_share_id", 1, 6000), row("share_id", 2, 6001)],                                      # shares differ
    [row("ondate_share_id", 1, None), row("share_id", 2, None)],                                      # no shares
    [row("holder_id", 1, 6000), row("share_id", 2, 6000)],                                            # wrong scheme
])
def test_twins_need_exactly_one_candidate_on_each_side_with_equal_name_and_shares(rows):
    out = resolve(rows)
    assert len(out) == len(rows) and all(g["basis"] == "single" for g in out)


def test_a_linked_or_multi_row_group_is_not_a_twin_candidate():
    xref = [link("ondate_share_id", 1, 50)]                     # the ondate row is linked elsewhere
    assert len(resolve(twin_rows(), xref=xref)) == 2
    duplicated = [row("ondate_share_id", 1, 6000), row("ondate_share_id", 1, 6000), row("share_id", 2, 6000)]
    assert len(resolve(duplicated)) == 2                         # the ondate group has two member rows


def test_independent_bucket_pairs_are_merged_separately():
    rows = [row("ondate_share_id", 1, 6000, name="a"), row("share_id", 2, 6000, name="a"),
            row("ondate_share_id", 3, 7000, name="b"), row("share_id", 4, 7000, name="b")]
    out = resolve(rows)
    assert [g["group_key"] for g in out] == ["share_id:4", "share_id:2"]       # shares desc
    assert [g["basis"] for g in out] == ["majority_twin", "majority_twin"]


# ============================================================================================
# 6. the "unresolved" flag
# ============================================================================================
def test_groups_sharing_shares_and_name_key_are_all_flagged_unresolved():
    out = resolve([row(sid=1, shares=500), row(sid=2, shares=500), row(sid=3, shares=500), row(sid=4, shares=400)])
    assert {g["group_key"]: g["unresolved"] for g in out} == {
        "share_id:1": True, "share_id:2": True, "share_id:3": True, "share_id:4": False}


def test_the_unresolved_check_uses_name_key_not_the_display_name():
    same_key_other_name = resolve([row(sid=1, shares=500, name="a", name_key="k"),
                                   row(sid=2, shares=500, name="b", name_key="k")])
    assert [g["unresolved"] for g in same_key_other_name] == [True, True]
    same_name_other_key = resolve([row(sid=1, shares=500, name="a", name_key="k1"),
                                   row(sid=2, shares=500, name="a", name_key="k2")])
    assert [g["unresolved"] for g in same_name_other_key] == [False, False]


def test_holders_without_shares_are_never_flagged():
    out = resolve([row(sid=1, shares=None), row(sid=2, shares=None)])
    assert [g["unresolved"] for g in out] == [False, False]


def test_a_merged_twin_does_not_conflict_with_its_own_pair_but_can_with_a_third_group():
    rows = twin_rows(6000) + [row("holder_id", 9, 6000)]        # same shares and name as the merged group
    out = by_key(resolve(rows))
    assert set(out) == {"share_id:2", "holder_id:9"}
    assert out["share_id:2"]["unresolved"] is True and out["holder_id:9"]["unresolved"] is True


# ============================================================================================
# 7. ordering
# ============================================================================================
def test_groups_are_ordered_by_shares_descending_with_none_last_and_ties_in_first_seen_order():
    rows = [row(sid=1, shares=500, name="a"), row(sid=2, shares=500, name="b"), row(sid=3, shares=None),
            row(sid=4, shares=900), row(sid=5, shares=0, name="c")]
    assert [g["group_key"] for g in resolve(rows)] == [
        "share_id:4", "share_id:1", "share_id:2", "share_id:5", "share_id:3"]    # 0 sorts before None


def test_the_resolution_is_deterministic_for_shuffled_input():
    rows = twin_rows(6000) + [row("holder_id", 9, 1000, name="x"), row("holder_id", 10, 1000, name="y"),
                              row("holder_id", 11, None, name="z")]
    rnd = random.Random(11)
    baseline = None
    for _ in range(40):
        rnd.shuffle(rows)
        out = {g["group_key"]: {k: v for k, v in g.items() if k != "members"} for g in resolve(list(rows))}
        baseline = baseline or out
        assert out == baseline
