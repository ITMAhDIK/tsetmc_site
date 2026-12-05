"""Versioned Phase 1 event ingestion endpoint; legacy v0 payloads remain accepted."""
from __future__ import annotations
import logging
import os
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.ingestion import record_event_batch
from analytics_service.service import AnalyticsRateLimited

router = APIRouter(prefix="/analytics", tags=["analytics"])
CONSENT_VERSION = os.getenv("SAAS_ANALYTICS_CONSENT_VERSION", "v1")[:24]
logger = logging.getLogger(__name__)

class EventBatchV1(BaseModel):
    model_config = ConfigDict(extra="ignore")
    events: list[object] = Field(min_length=1, max_length=50)

@router.post("/events")
def capture_events_v1(body: EventBatchV1, user=Depends(current_user), conn=Depends(get_conn)):
    try:
        result = record_event_batch(conn, user_id=user["id"], session_id=user["session_id"],
                                    consent_version=CONSENT_VERSION, events=body.events)
        is_legacy_batch = all(
            isinstance(event, dict) and event.get("event_schema_version", 0) == 0
            for event in body.events
        )
        if is_legacy_batch and result["conflicts"] == 0 and result["rejected"] == 0:
            return {key: result[key] for key in ("received", "inserted", "duplicates")}
        return result
    except AnalyticsRateLimited:
        logger.warning("analytics_ingestion_rate_limited")
        raise HTTPException(status_code=429, detail="analytics event budget exceeded",
                            headers={"Retry-After": "60"}) from None
    except PermissionError:
        raise HTTPException(status_code=403, detail="current product analytics consent is required") from None
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="invalid event batch") from None
    except Exception:
        logger.error("analytics_ingestion_database_or_internal_failure")
        raise HTTPException(status_code=503, detail="analytics ingestion unavailable") from None
