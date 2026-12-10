"""Property-based tests (hypothesis) for the invariants in MASTER_PLAN §1."""
from __future__ import annotations

import math
import random

from hypothesis import given, settings, strategies as st

from sector_index_v2.core import divisor
from sector_index_v2.core.engine import MemberDay, index_step
from sector_index_v2.core.weights import cap_weights, capped_weights, equal_weights

caps_st = st.dictionaries(
    st.text(alphabet="abcdefgh", min_size=1, max_size=3),
    st.floats(min_value=1e-3, max_value=1e12, allow_nan=False, allow_infinity=False),
    min_size=1, max_size=30,
)
rets_st = st.floats(min_value=-0.45, max_value=0.45, allow_nan=False, allow_infinity=False)


@settings(max_examples=200, deadline=None)
@given(caps_st)
def test_cap_and_equal_weights_sum_to_one_and_are_non_negative(caps):
    for w in (cap_weights(caps), equal_weights(caps)):
        assert abs(math.fsum(w.values()) - 1.0) < 1e-12
        assert all(x > 0 and math.isfinite(x) for x in w.values())


@settings(max_examples=200, deadline=None)
@given(caps_st, st.data())
def test_capped_weights_respect_ceiling_sum_and_order(caps, data):
    n = len(caps)
    m = data.draw(st.floats(min_value=1.0 / n, max_value=1.0))
    w = capped_weights(caps, m)
    assert abs(math.fsum(w.values()) - 1.0) < 1e-9
    assert all(0 < x <= m + 1e-9 for x in w.values())
    ids = sorted(caps, key=lambda k: caps[k])           # larger cap never gets a smaller weight
    for lo, hi in zip(ids, ids[1:]):
        assert w[lo] <= w[hi] + 1e-9


@settings(max_examples=200, deadline=None)
@given(caps_st, st.data())
def test_order_invariance_is_bit_identical(caps, data):
    w = cap_weights(caps)
    rets = {k: data.draw(rets_st) for k in w}
    a = [MemberDay(k, w[k], rets[k]) for k in w]
    b = a[:]
    random.Random(7).shuffle(b)
    sa, sb = index_step(a), index_step(b)
    assert sa.index_return == sb.index_return            # exact equality, not approx
    assert sa.contributions == sb.contributions


@settings(max_examples=200, deadline=None)
@given(caps_st, rets_st)
def test_identical_member_returns_give_that_return_and_zero_gives_zero(caps, r):
    w = cap_weights(caps)
    step = index_step([MemberDay(k, w[k], r) for k in w])
    assert abs(step.index_return - r) < 1e-12
    zero = index_step([MemberDay(k, w[k], 0.0) for k in w])
    assert zero.index_return == 0.0


@settings(max_examples=200, deadline=None)
@given(caps_st, st.data())
def test_contributions_reconcile_to_index_return(caps, data):
    w = cap_weights(caps)
    members = [MemberDay(k, w[k], data.draw(st.one_of(st.none(), rets_st))) for k in w]
    for policy in ("renormalize", "zero"):
        step = index_step(members, policy)
        if step.index_return is not None:
            assert abs(math.fsum(step.contributions.values()) - step.index_return) < 1e-12
            assert 0.0 <= step.coverage <= 1.0 + 1e-12


@settings(max_examples=150, deadline=None)
@given(st.lists(st.tuples(
    st.floats(min_value=1, max_value=1e4), st.floats(min_value=1, max_value=1e4),
    st.floats(min_value=1, max_value=1e4), st.floats(min_value=1e3, max_value=1e9),
    st.floats(min_value=1e3, max_value=1e9)), min_size=1, max_size=15))
def test_divisor_formulation_matches_chain_linking_across_a_share_event(rows):
    """rows = (P0, P1, P2, S_old, S_new). Event happens at the close of session 1."""
    base = 1000.0
    m = lambda ps, ss: math.fsum(p * s for p, s in zip(ps, ss))
    P0 = [r[0] for r in rows]; P1 = [r[1] for r in rows]; P2 = [r[2] for r in rows]
    S0 = [r[3] for r in rows]; S1 = [r[4] for r in rows]
    d0 = divisor.initial_divisor(m(P0, S0), base)
    l1 = divisor.level(m(P1, S0), d0)
    d1 = divisor.adjust_divisor(d0, m(P1, S0), m(P1, S1))
    l2 = divisor.level(m(P2, S1), d1)
    ids = [str(i) for i in range(len(rows))]
    w0 = cap_weights({k: p * s for k, p, s in zip(ids, P0, S0)})
    w1 = cap_weights({k: p * s for k, p, s in zip(ids, P1, S1)})
    r1 = index_step([MemberDay(k, w0[k], p1 / p0 - 1) for k, p0, p1 in zip(ids, P0, P1)]).index_return
    r2 = index_step([MemberDay(k, w1[k], p2 / p1 - 1) for k, p1, p2 in zip(ids, P1, P2)]).index_return
    assert math.isclose(l1, base * (1 + r1), rel_tol=1e-9)
    assert math.isclose(l2, base * (1 + r1) * (1 + r2), rel_tol=1e-9)
