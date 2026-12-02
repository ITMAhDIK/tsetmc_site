from datetime import date, timedelta

from investor_relationship_service.engine import InvestorEvent, compute_relationships


def test_1000_instrument_universe_uses_bounded_sparse_candidate_expansion():
    events = []
    first = date(2026, 1, 1)
    for instrument_index in range(1000):
        for investor_index in range(4):
            investor_id = instrument_index * 4 + investor_index + 1
            start = first + timedelta(days=instrument_index % 20)
            events.append(InvestorEvent(
                investor_key=f"share_id:{investor_id}", id_scheme="share_id",
                shareholder_id=investor_id, ins_code=f"INS{instrument_index}",
                symbol=f"S{instrument_index}", sector_code=f"G{instrument_index % 10}",
                sector_name=f"Group {instrument_index % 10}", direction="increase",
                start_date=start, end_date=start + timedelta(days=1),
                identity_confidence=0.78, source_confidence=1.0,
            ))
    edges = compute_relationships(events, as_of_date="2026-02-01")
    assert len(events) == 4000
    assert edges
    assert len(edges) < 100_000
