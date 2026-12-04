from ..engine.event_processor import normalize_event, EventIncomplete, EventUnsupported
from ..models.constituent import MembershipConfidence
from ..models.corporate_action import EventStatus
from ..repositories.constituent_repository import ConstituentRepository
from ..repositories.event_repository import EventRepository


class SectorIndexManagementService:
    def __init__(self,database_path):
        self.memberships=ConstituentRepository(database_path)
        self.events=EventRepository(database_path)

    def constituents_for_index(self,index_id):
        return self.memberships.to_phase1_constituents(index_id)

    def change_group(self,ins_code,old_sector,new_sector,effective_date,*,
                     source_reference,confidence=MembershipConfidence.SOURCE_CONFIRMED):
        return self.memberships.change_group(
            ins_code,old_sector,new_sector,effective_date,
            source_reference=source_reference,confidence=confidence)

    def actions_for_range(self,ins_code,start_date,end_date):
        actions,incomplete,unsupported=[],[],[]
        rows=self.events.events(ins_code=ins_code,start_date=start_date,end_date=end_date,
            statuses=[EventStatus.VALIDATED,EventStatus.SCHEDULED,EventStatus.APPLIED])
        for event in rows:
            try:
                action=normalize_event(event)
                if action is not None: actions.append(action)
            except EventIncomplete as exc:
                incomplete.append({"event_id":event.event_id,"reason":str(exc)})
            except EventUnsupported as exc:
                unsupported.append({"event_id":event.event_id,"reason":str(exc)})
        return {"actions":actions,"incomplete":incomplete,"unsupported":unsupported}

    def calculation_gate(self,ins_code,day):
        if self.events.is_suspended(ins_code,day):
            return {"allowed":False,"reason":"ordinary price refresh is suspended; use the explicit index observation policy"}
        return {"allowed":True,"reason":"no active suspension event"}

    def trading_observation_policy(self,ins_code,day):
        """Return the verified policy an index adapter must apply for this session."""
        event=self.events.active_suspension_event(ins_code,day)
        if event is None:
            return {
                "trading_status":"trading",
                "source_reference":None,
                "price_policy":"use_observed_official_close",
                "weight_policy":"normal_prior_close_weight_drift",
            }
        return {
            "trading_status":"suspended",
            "source_reference":event.source_reference,
            "price_policy":"carry_forward_last_official_close",
            "weight_policy":"prior_close_weight_then_normal_portfolio_drift",
            "requires_previous_official_close":True,
        }

    def ingest_event(self,event,*,change_reason="source ingestion"):
        return self.events.ingest(event,change_reason=change_reason)

    def correct_event(self,event,*,reason):
        if self.events.get(event.event_id) is None: raise KeyError(event.event_id)
        return self.events.ingest(event,change_reason=reason)

    def mark_applied(self,event_id,calculation_fingerprint,explanation):
        return self.events.record_application(event_id,calculation_fingerprint,explanation)

    def quality_report(self):
        return {"membership":self.memberships.data_quality_report(),
                "events":self.events.data_quality_report()}
