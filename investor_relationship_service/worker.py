"""Periodic rebuild worker for the derived Investor Relationship graph."""
from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import time
from pathlib import Path

from .repository import RelationshipDataUnavailable, _readonly_uri, rebuild_relationship_database

logger = logging.getLogger("investor_relationship_worker")


def _source_refresh_marker(sidecar_path: str) -> str | None:
    if not Path(sidecar_path).is_file():
        return None
    try:
        conn = sqlite3.connect(_readonly_uri(sidecar_path), uri=True, timeout=5)
        try:
            row = conn.execute("SELECT value FROM site_meta WHERE key='last_refresh'").fetchone()
            return str(row[0]) if row and row[0] else None
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def run(args) -> None:
    last_marker = None
    while True:
        marker = _source_refresh_marker(args.sidecar)
        output_exists = Path(args.output).is_file()
        if marker and (args.once or marker != last_marker or not output_exists):
            try:
                result = rebuild_relationship_database(
                    source_db_path=args.source, sidecar_path=args.sidecar,
                    output_db_path=args.output, site_dir=args.site_dir,
                    proximity_days=args.proximity_days,
                    proximity_tau_days=args.proximity_tau_days,
                    recency_half_life_days=args.half_life_days,
                    score_scale=args.score_scale, episode_gap_days=args.episode_gap_days,
                    max_instrument_candidates_per_event=args.max_instrument_candidates_per_event,
                    max_sector_candidates_per_event=args.max_sector_candidates_per_event,
                )
                last_marker = marker
                logger.info(
                    "published graph snapshot: investors=%s relationships=%s events=%s",
                    result["investors"], result["relationships"], result["events"],
                )
            except RelationshipDataUnavailable as exc:
                logger.warning("graph rebuild postponed: %s", exc)
            except Exception:
                logger.exception("graph rebuild failed; previous snapshot remains available")
        elif args.once:
            raise RuntimeError("no completed market refresh marker is available")
        if args.once:
            return
        time.sleep(args.interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=os.getenv("INVESTOR_RELATIONSHIP_SOURCE_DB_PATH", "/data/source/market.sqlite"))
    parser.add_argument("--sidecar", default=os.getenv("INVESTOR_RELATIONSHIP_SIDECAR_PATH", "/var/lib/tloomberg/site_data.sqlite"))
    parser.add_argument("--output", default=os.getenv("INVESTOR_RELATIONSHIP_DB_PATH", "/var/lib/tloomberg/relationships/investor_relationships.sqlite"))
    parser.add_argument("--site-dir", default=os.getenv("INVESTOR_RELATIONSHIP_SITE_DIR", "/app/docs"))
    parser.add_argument("--interval-seconds", type=int, default=int(os.getenv("INVESTOR_RELATIONSHIP_INTERVAL_SECONDS", "900")))
    parser.add_argument("--proximity-days", type=int, default=int(os.getenv("INVESTOR_RELATIONSHIP_PROXIMITY_DAYS", "30")))
    parser.add_argument("--proximity-tau-days", type=float, default=float(os.getenv("INVESTOR_RELATIONSHIP_PROXIMITY_TAU_DAYS", "15")))
    parser.add_argument("--half-life-days", type=float, default=float(os.getenv("INVESTOR_RELATIONSHIP_HALF_LIFE_DAYS", "90")))
    parser.add_argument("--score-scale", type=float, default=float(os.getenv("INVESTOR_RELATIONSHIP_SCORE_SCALE", "3")))
    parser.add_argument("--episode-gap-days", type=int, default=int(os.getenv("INVESTOR_RELATIONSHIP_EPISODE_GAP_DAYS", "5")))
    parser.add_argument("--max-instrument-candidates-per-event", type=int, default=int(os.getenv("INVESTOR_RELATIONSHIP_MAX_INSTRUMENT_CANDIDATES", "1000")))
    parser.add_argument("--max-sector-candidates-per-event", type=int, default=int(os.getenv("INVESTOR_RELATIONSHIP_MAX_SECTOR_CANDIDATES", "20")))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval_seconds < 30:
        parser.error("--interval-seconds must be at least 30")
    if args.proximity_days < 0 or args.episode_gap_days < 0:
        parser.error("time windows must be non-negative")
    if args.max_instrument_candidates_per_event < 1 or args.max_sector_candidates_per_event < 1:
        parser.error("candidate limits must be positive")
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    run(args)


if __name__ == "__main__":
    main()
