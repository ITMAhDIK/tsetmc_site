#!/usr/bin/env python3
"""Synthetic Phase 2 membership/event benchmarks; never opens production stores."""
import json
import tempfile
import time
import tracemalloc
from pathlib import Path

from sector_index_service.engine.event_processor import normalize_event
from sector_index_service.models.constituent import MembershipConfidence, SectorIndexConstituent
from sector_index_service.models.corporate_action import (
    DataConfidence, EventStatus, SectorIndexEvent, SectorIndexEventType,
)
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.repositories.event_repository import EventRepository, deterministic_event_id


def timed(call):
    start=time.perf_counter()
    result=call()
    return result,time.perf_counter()-start


def membership_benchmark(size,root):
    path=root/f"membership-{size}.sqlite"
    repo=ConstituentRepository(path)
    rows=[
        SectorIndexConstituent(
            "G1:sector_cap_price","G1",f"I{i:06d}","2020-01-01",
            initial_weight=None,adjustment_factor="1",
            membership_source="benchmark://synthetic",
            membership_confidence=MembershipConfidence.SOURCE_CONFIRMED,
        )
        for i in range(size)
    ]
    tracemalloc.start()
    _,insert_seconds=timed(lambda:repo.bulk_save_memberships(rows))
    reconstructed,lookup_seconds=timed(lambda:repo.membership_as_of(
        "G1:sector_cap_price","2025-01-01"))
    _,duplicate_seconds=timed(lambda:repo.save_membership(rows[0]))
    _,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "membership_records":size,"insert_seconds":round(insert_seconds,6),
        "reconstruction_seconds":round(lookup_seconds,6),
        "reconstructed_count":len(reconstructed),
        "duplicate_detection_seconds":round(duplicate_seconds,6),
        "peak_traced_memory_bytes":peak,
    }


def event_benchmark(root):
    path=root/"events-10000.sqlite"
    repo=EventRepository(path)
    detected=[]
    normalized=[]
    for i in range(10000):
        code=f"I{i%1000:06d}"
        ref=f"benchmark://event/{i}"
        event_id=deterministic_event_id("benchmark",ref,code,SectorIndexEventType.CASH_DIVIDEND)
        detected.append(SectorIndexEvent(
            event_id,code,SectorIndexEventType.CASH_DIVIDEND,"2026-01-02",
            "benchmark",ref,status=EventStatus.DETECTED,confidence=DataConfidence.SOURCE_CONFIRMED,
        ))
        normalized.append(SectorIndexEvent(
            f"norm-{i}",code,SectorIndexEventType.CASH_DIVIDEND,"2026-01-02",
            "benchmark",f"benchmark://norm/{i}",status=EventStatus.VALIDATED,
            confidence=DataConfidence.VERIFIED,ex_date="2026-01-02",cash_amount="1",
        ))
    tracemalloc.start()
    _,insert_seconds=timed(lambda:repo.bulk_ingest_detected(detected))
    found,lookup_seconds=timed(lambda:repo.events(ins_code="I000001"))
    _,duplicate_seconds=timed(lambda:repo.ingest(detected[0]))
    actions,normalization_seconds=timed(lambda:[normalize_event(item) for item in normalized])
    _,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "event_records":10000,"bulk_ingest_seconds":round(insert_seconds,6),
        "event_lookup_seconds":round(lookup_seconds,6),"lookup_result_count":len(found),
        "duplicate_detection_seconds":round(duplicate_seconds,6),
        "normalization_seconds":round(normalization_seconds,6),
        "normalized_count":len(actions),"peak_traced_memory_bytes":peak,
    }


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",default="output/sector_index_phase2_benchmark.json")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="sector-index-phase2-") as tmp:
        root=Path(tmp)
        report={
            "scope":"synthetic isolated SQLite only; no production or market database access",
            "membership":[membership_benchmark(n,root) for n in (1000,10000,100000)],
            "events":event_benchmark(root),
        }
    target=Path(args.output)
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
