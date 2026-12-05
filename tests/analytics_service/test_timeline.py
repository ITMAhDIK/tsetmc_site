from uuid import uuid4
from analytics_service.timeline import analytics_session_id, _sequence_gaps, _entry_status


def test_analytics_session_id_is_deterministic_and_not_identity_session_id():
    user,identity=uuid4(),uuid4()
    assert analytics_session_id(user,identity)==analytics_session_id(user,identity)
    assert analytics_session_id(user,identity)!=identity


def test_sequence_gaps_are_detected_without_renumbering():
    instance=uuid4()
    rows=[{"id":uuid4(),"client_instance_id":instance,"client_sequence":1,"event_order":1},
          {"id":uuid4(),"client_instance_id":instance,"client_sequence":4,"event_order":2},
          {"id":uuid4(),"client_instance_id":instance,"client_sequence":5,"event_order":3}]
    gaps=_sequence_gaps(rows)
    assert rows[1]["id"] in gaps
    assert rows[0]["id"] not in gaps


def test_legacy_and_clock_skew_events_keep_uncertainty():
    legacy={"event_schema_version":0,"timestamp_validation_status":"legacy_unavailable"}
    skew={"event_schema_version":1,"timestamp_validation_status":"clock_skew_suspect"}
    assert _entry_status(legacy,False,False)=="legacy_unavailable"
    assert _entry_status(skew,False,False)=="clock_skew_suspect"


def test_cross_instance_timeline_is_not_promoted_to_trusted():
    row={"event_schema_version":1,"timestamp_validation_status":"trusted"}
    assert _entry_status(row,True,False)=="best_effort"
    assert _entry_status(row,True,True)=="ambiguous"
