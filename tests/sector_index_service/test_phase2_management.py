from dataclasses import replace

import pytest

from sector_index_service.engine.event_processor import EventIncomplete, EventUnsupported, normalize_event
from sector_index_service.engine.index_calculator import CorporateActionCoverage, PriceObservation, calculate_sector_indices
from sector_index_service.models.constituent import Constituent, MembershipConfidence, SectorIndexConstituent
from sector_index_service.models.corporate_action import (
    CorporateAction, CorporateActionType, DataConfidence, EventStatus, SectorIndexEvent, SectorIndexEventType,
)
from sector_index_service.repositories.constituent_repository import ConstituentRepository, MembershipConflict
from sector_index_service.repositories.event_repository import EventRepository, EventConflict
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
from sector_index_service.services.management import SectorIndexManagementService


VARIANTS=("sector_cap_price","sector_equal_price","sector_cap_total_return","sector_equal_total_return")


def membership(index_id="G1:sector_cap_price",sector="G1",code="A",start="2026-01-01",
               end=None,confidence=MembershipConfidence.SOURCE_CONFIRMED):
    return SectorIndexConstituent(
        index_id,sector,code,start,end,"0.25","1","fixture://classification-history",
        confidence,"fixture://membership-removal" if end else None,
        MembershipConfidence.SOURCE_CONFIRMED if end else None,
    )


def event(event_id="E1",kind=SectorIndexEventType.CASH_DIVIDEND,**kwargs):
    defaults=dict(
        event_id=event_id,ins_code="A",event_type=kind,effective_date="2026-01-03",
        source_id="codal-fixture",source_reference=f"fixture://{event_id}",
        status=EventStatus.VALIDATED,confidence=DataConfidence.VERIFIED,
    )
    defaults.update(kwargs)
    return SectorIndexEvent(**defaults)


def test_membership_inclusive_start_exclusive_end_and_delisted_history(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    repo.save_membership(membership(end="2026-01-05"))
    assert [x.ins_code for x in repo.membership_as_of("G1:sector_cap_price","2026-01-01")]==["A"]
    assert [x.ins_code for x in repo.membership_as_of("G1:sector_cap_price","2026-01-04")]==["A"]
    assert repo.membership_as_of("G1:sector_cap_price","2026-01-05")==[]
    assert len(repo.history(ins_code="A"))==1


def test_membership_duplicate_idempotent_conflict_and_overlap_detection(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    item=membership()
    assert repo.save_membership(item) is True
    assert repo.save_membership(item) is False
    with pytest.raises(MembershipConflict,match="different content"):
        repo.save_membership(replace(item,initial_weight="0.5"))
    with pytest.raises(MembershipConflict,match="overlapping membership"):
        repo.save_membership(membership("G2:sector_cap_price","G2",start="2026-01-03"))


def test_historical_group_change_closes_old_and_opens_new_atomically(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    for variant in VARIANTS: repo.save_membership(membership(f"G1:{variant}"))
    changed=repo.change_group("A","G1","G2","2026-02-01",source_reference="fixture://group-change")
    assert len(changed)==4
    assert len(repo.membership_as_of("G1:sector_cap_price","2026-01-31"))==1
    assert repo.membership_as_of("G1:sector_cap_price","2026-02-01")==[]
    new=repo.membership_as_of("G2:sector_cap_price","2026-02-01")
    assert len(new)==1 and new[0].valid_from=="2026-02-01"
    old=repo.history(ins_code="A")[0]
    assert old.valid_to=="2026-02-01" and old.valid_to_source_reference=="fixture://group-change"


def test_failed_group_change_rolls_back_every_variant(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    repo.save_membership(membership("G1:sector_cap_price"))
    with pytest.raises(KeyError):
        repo.change_group("A","G1","G2","2026-02-01",source_reference="fixture://bad")
    assert len(repo.history(ins_code="A"))==1 and repo.history(ins_code="A")[0].valid_to is None


def test_unknown_historical_group_is_issue_not_fabricated_membership(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    repo.record_unresolved("A","G1","fixture://current-snapshot","historical effective date unknown")
    assert repo.membership_as_of("G1:sector_cap_price","2020-01-01")==[]
    assert repo.data_quality_report()["unresolved_issues"]==1
    assert repo.data_quality_report()["membership_records"]==0


def test_low_confidence_membership_is_visible_but_excluded_from_calculation(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    repo.save_membership(membership(confidence=MembershipConfidence.INFERRED))
    assert repo.membership_as_of("G1:sector_cap_price","2026-01-02")==[]
    assert len(repo.membership_as_of("G1:sector_cap_price","2026-01-02",include_unverified=True))==1
    assert repo.to_phase1_constituents("G1:sector_cap_price")==[]


def test_bulk_membership_import_is_idempotent_and_validates_duplicates(tmp_path):
    repo=ConstituentRepository(tmp_path/"membership.sqlite")
    rows=[membership(code=f"I{i:04d}") for i in range(25)]
    assert repo.bulk_save_memberships(rows)==25
    assert repo.bulk_save_memberships(rows)==25
    assert len(repo.membership_as_of("G1:sector_cap_price","2026-01-02"))==25


def test_cash_dividend_uses_ex_date_not_announcement_date():
    source=event(announcement_date="2025-12-01",ex_date="2026-01-04",cash_amount="5")
    action=normalize_event(source)
    assert action.effective_date=="2026-01-04" and action.cash_dividend_per_share==5
    with pytest.raises(EventIncomplete,match="ex_date"):
        normalize_event(event(event_id="NO-EX-DATE",cash_amount="5"))


def test_retained_earnings_increase_requires_verified_share_counts():
    source=event(kind=SectorIndexEventType.RETAINED_EARNINGS_INCREASE,old_shares="1000",new_shares="1500")
    action=normalize_event(source)
    assert action.action_type==CorporateActionType.STOCK_DIVIDEND
    assert action.share_ratio_new_over_old==1.5
    with pytest.raises(EventIncomplete,match="missing required fields"):
        normalize_event(event(kind=SectorIndexEventType.RETAINED_EARNINGS_INCREASE))


@pytest.mark.parametrize("kind,factor",[
    (SectorIndexEventType.STOCK_SPLIT,"2"),(SectorIndexEventType.REVERSE_SPLIT,"0.5")])
def test_forward_and_reverse_split_are_normalized(kind,factor):
    action=normalize_event(event(kind=kind,adjustment_factor=factor))
    assert action.action_type==CorporateActionType.STOCK_SPLIT
    assert action.share_ratio_new_over_old==float(factor)


def test_cash_capital_increase_and_rights_issue_require_full_entitlement_data():
    source=event(kind=SectorIndexEventType.CASH_CAPITAL_INCREASE,old_shares="1000",new_shares="1200",
                 subscription_price="50",reference_price="100",rights_value="8")
    action=normalize_event(source)
    assert action.action_type==CorporateActionType.RIGHTS_ISSUE and action.rights_value_per_share==8
    incomplete=event(event_id="E2",kind=SectorIndexEventType.RIGHTS_ISSUE,old_shares="1000",
                     new_shares="1200",subscription_price="50",reference_price="100")
    with pytest.raises(EventIncomplete,match="rights_value"):
        normalize_event(incomplete)


def test_rights_value_preserves_phase1_price_and_total_return_continuity():
    rows=[PriceObservation("2026-01-01","A",100,1000,"G1"),
          PriceObservation("2026-01-02","A",90,1000,"G1")]
    right=CorporateAction("R1","A","2026-01-02",CorporateActionType.RIGHTS_ISSUE,
                          rights_value_per_share=10,source_ref="fixture://rights")
    coverage=CorporateActionCoverage("2026-01-01","2026-01-02",True,True,"fixture://complete-actions")
    result=calculate_sector_indices(
        "G1",rows,[Constituent("A","G1","2026-01-01")],[right],
        base_date="2026-01-01",coverage=coverage)
    assert result["G1:sector_cap_price"][-1].value==pytest.approx(1000)
    assert result["G1:sector_equal_price"][-1].value==pytest.approx(1000)
    assert result["G1:sector_cap_total_return"][-1].value==pytest.approx(1000)


def test_issued_share_change_is_price_only_not_total_return_entitlement():
    action=normalize_event(event(kind=SectorIndexEventType.ISSUED_SHARES_CHANGE,
                                 old_shares="1000",new_shares="1100"))
    assert action.action_type==CorporateActionType.SHARE_CHANGE
    from sector_index_service.engine.corporate_actions import UnsupportedCorporateAction,actions_by_instrument_date
    with pytest.raises(UnsupportedCorporateAction,match="no verified total-return entitlement"):
        actions_by_instrument_date([action],total_return=True)


def test_merger_and_special_distribution_are_explicitly_unsupported():
    with pytest.raises(EventUnsupported,match="merger"):
        normalize_event(event(kind=SectorIndexEventType.MERGER,successor_ins_code="B"))
    with pytest.raises(EventUnsupported,match="special_distribution"):
        normalize_event(event(kind=SectorIndexEventType.SPECIAL_DISTRIBUTION))


def test_unverified_or_detected_events_never_enter_calculation():
    with pytest.raises(EventIncomplete,match="not calculation-ready"):
        normalize_event(event(status=EventStatus.DETECTED))
    with pytest.raises(EventIncomplete,match="confidence inferred"):
        normalize_event(event(confidence=DataConfidence.INFERRED))


def test_event_ingestion_is_idempotent_and_source_conflicts_fail(tmp_path):
    repo=EventRepository(tmp_path/"events.sqlite")
    source=event()
    assert repo.ingest(source)["created"] is True
    assert repo.ingest(source)["created"] is False
    with pytest.raises(EventConflict):
        repo.ingest(replace(source,event_id="E-other",cash_amount="6"))


def test_event_correction_creates_revision_and_controlled_rebuild_request(tmp_path):
    path=tmp_path/"events.sqlite"
    members=ConstituentRepository(path); members.save_membership(membership())
    repo=EventRepository(path); original=event(); repo.ingest(original)
    corrected=replace(original,cash_amount="7",effective_date="2026-01-02",ex_date="2026-01-02")
    result=repo.ingest(corrected,change_reason="source published corrected ex-date and amount")
    assert result["corrected"] is True and result["revision"]==2
    requests=repo.rebuild_requests()
    assert any(x["earliest_affected_date"]=="2026-01-02" and x["affected_sector_codes"]==["G1"] for x in requests)
    assert repo.data_quality_report()["revisions"]==1


def test_correction_marks_only_affected_index_rows_stale(tmp_path):
    path=tmp_path/"events.sqlite"
    members=ConstituentRepository(path); members.save_membership(membership())
    index_repo=IndexRepository(path)
    definition=IndexDefinition("G1:sector_cap_price","G1",IndexVariant.SECTOR_CAP_PRICE)
    unrelated=IndexDefinition("G2:sector_cap_price","G2",IndexVariant.SECTOR_CAP_PRICE)
    index_repo.save_definition(definition)
    index_repo.save_definition(unrelated)
    index_repo.save_values([
        IndexValue(definition.index_id,"2026-01-01",1000,None,1,1000,1),
        IndexValue(definition.index_id,"2026-01-03",1010,.01,1,1010,1),
        IndexValue(unrelated.index_id,"2026-01-03",1005,.005,1,1005,1)])
    events=EventRepository(path)
    source=event(kind=SectorIndexEventType.RIGHTS_ISSUE,old_shares="1000",new_shares="1200",
                 subscription_price="50",reference_price="100",rights_value="8")
    events.ingest(source)
    events.ingest(replace(source,rights_value="9"),change_reason="correction")
    history=index_repo.history(definition.index_id)
    assert history[0]["quality_status"]=="valid"
    assert history[1]["quality_status"]=="stale"
    assert index_repo.history(unrelated.index_id)[0]["quality_status"]=="valid"


def test_event_lifecycle_application_and_cancellation_are_audited_and_idempotent(tmp_path):
    repo=EventRepository(tmp_path/"events.sqlite")
    source=event(status=EventStatus.DETECTED,ex_date="2026-01-03"); repo.ingest(source)
    with pytest.raises(ValueError,match="invalid event transition"):
        repo.transition("E1",EventStatus.APPLIED)
    repo.transition("E1",EventStatus.VALIDATED)
    repo.transition("E1",EventStatus.SCHEDULED)
    assert repo.record_application("E1","fingerprint-1","divisor/return adjustment") is True
    assert repo.record_application("E1","fingerprint-1","divisor/return adjustment") is False
    assert repo.get("E1").status==EventStatus.APPLIED
    assert repo.transition("E1",EventStatus.CANCELLED,reason="source cancelled")
    assert repo.get("E1").status==EventStatus.CANCELLED
    assert any(x["revision"]==2 for x in repo.rebuild_requests())
    assert repo.data_quality_report()["audit_entries"]>=5


def test_suspension_and_resumption_gate_without_stale_price_fallback(tmp_path):
    service=SectorIndexManagementService(tmp_path/"service.sqlite")
    service.ingest_event(event(event_id="SUSP",kind=SectorIndexEventType.TRADING_SUSPENSION,
                              effective_date="2026-01-02"))
    service.ingest_event(event(event_id="RESUME",kind=SectorIndexEventType.TRADING_RESUMPTION,
                               effective_date="2026-01-05"))
    assert service.calculation_gate("A","2026-01-03")["allowed"] is False
    assert service.calculation_gate("A","2026-01-05")["allowed"] is True
    suspended = service.trading_observation_policy("A", "2026-01-03")
    assert suspended["trading_status"] == "suspended"
    assert suspended["source_reference"] == "fixture://SUSP"
    assert suspended["price_policy"] == "carry_forward_last_official_close"
    assert suspended["weight_policy"] == "prior_close_weight_then_normal_portfolio_drift"
    resumed = service.trading_observation_policy("A", "2026-01-05")
    assert resumed["trading_status"] == "trading"
    assert resumed["price_policy"] == "use_observed_official_close"






def test_cash_dividend_invalidates_total_return_series_only(tmp_path):
    path=tmp_path/"dividend.sqlite"
    members=ConstituentRepository(path); members.save_membership(membership())
    repo=IndexRepository(path)
    definitions=[
        IndexDefinition(f"G1:{variant}","G1",IndexVariant(variant))
        for variant in VARIANTS
    ]
    for definition in definitions:
        repo.save_definition(definition)
        repo.save_values([IndexValue(definition.index_id,"2026-01-04",1000,None,1,1000,1)])
    events=EventRepository(path)
    events.ingest(event(event_id="DIV",ex_date="2026-01-04",cash_amount="5"))
    for variant in VARIANTS:
        status=repo.history(f"G1:{variant}")[0]["quality_status"]
        if variant.endswith("total_return"):
            assert status=="stale"
        else:
            assert status=="valid"


def test_event_range_queries_use_ex_date_for_cash_dividends(tmp_path):
    repo=EventRepository(tmp_path/"events.sqlite")
    source=event(effective_date="2026-01-02",announcement_date="2025-12-01",
                 ex_date="2026-01-05",cash_amount="3")
    repo.ingest(source)
    assert repo.events(ins_code="A",start_date="2026-01-05",end_date="2026-01-05")[0].event_id=="E1"
    assert repo.events(ins_code="A",start_date="2026-01-02",end_date="2026-01-02")==[]


def test_conflicting_independent_sources_are_reported(tmp_path):
    repo=EventRepository(tmp_path/"events.sqlite")
    first=event(event_id="SRC1",source_id="source-a",source_reference="a://1",cash_amount="5")
    second=event(event_id="SRC2",source_id="source-b",source_reference="b://1",cash_amount="6")
    repo.ingest(first)
    repo.ingest(second)
    report=repo.data_quality_report()
    assert len(report["conflicting_source_payloads"])==1


def test_incomplete_event_is_reported_not_normalized(tmp_path):
    service=SectorIndexManagementService(tmp_path/"service.sqlite")
    incomplete=event(event_id="INCOMPLETE",ex_date=None,cash_amount=None,
                     status=EventStatus.INCOMPLETE,confidence=DataConfidence.INCOMPLETE)
    service.ingest_event(incomplete)
    result=service.actions_for_range("A","2026-01-01","2026-01-31")
    assert result["actions"]==[] and result["incomplete"]==[]
    report=service.quality_report()["events"]
    assert report["cash_dividends_missing_amount"]==1
