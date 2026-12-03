"""One-shot builder for the independent co-investment overlap graph."""
from __future__ import annotations

import argparse
import json
import logging
import os

from .overlap_repository import rebuild_co_investment_database

logger = logging.getLogger("investor_co_investment_worker")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--features",
        required=True,
        help="Read-only Phase 2 Feature Store database",
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Read-only market source database containing equity_universe",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Dedicated co-investment graph output database",
    )
    parser.add_argument(
        "--classification-store",
        default=None,
        help="Optional read-only Phase 3 classification database",
    )
    parser.add_argument("--classification-run-id", default=None)
    parser.add_argument("--feature-run-id", default=None)
    parser.add_argument("--as-of-date", default=None)
    parser.add_argument("--window-days", type=int, default=365)
    parser.add_argument("--min-common-companies", type=int, default=2)
    parser.add_argument("--min-shared-dates", type=int, default=2)
    parser.add_argument("--max-investors-per-company", type=int, default=1500)
    parser.add_argument("--max-candidate-pairs", type=int, default=1_000_000)
    parser.add_argument("--corporate-action-guard-days", type=int, default=1)
    parser.add_argument(
        "--site-dir",
        default=os.getenv("INVESTOR_RELATIONSHIP_SITE_DIR", "/app/docs"),
    )
    parser.add_argument(
        "--family-registry",
        default=None,
        help="Defaults to <site-dir>/data/instrument_families.json",
    )
    args = parser.parse_args()
    if args.window_days < 1:
        parser.error("--window-days must be positive")
    if args.min_common_companies < 1 or args.min_shared_dates < 1:
        parser.error("minimum company/date thresholds must be positive")
    if args.max_investors_per_company < 2 or args.max_candidate_pairs < 1:
        parser.error("candidate safety limits are invalid")
    if args.corporate_action_guard_days < 0:
        parser.error("--corporate-action-guard-days must be non-negative")

    family_registry = args.family_registry or (
        os.path.join(args.site_dir, "data", "instrument_families.json")
    )
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    result = rebuild_co_investment_database(
        feature_store_path=args.features,
        source_db_path=args.source,
        output_db_path=args.output,
        site_dir=args.site_dir,
        feature_run_id=args.feature_run_id,
        classification_store_path=args.classification_store,
        classification_run_id=args.classification_run_id,
        family_registry_path=family_registry,
        as_of_date=args.as_of_date,
        window_days=args.window_days,
        min_common_companies=args.min_common_companies,
        min_shared_dates=args.min_shared_dates,
        max_investors_per_company=args.max_investors_per_company,
        max_candidate_pairs=args.max_candidate_pairs,
        corporate_action_guard_days=args.corporate_action_guard_days,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    logger.info(
        "co-investment graph built: investors=%s relationships=%s",
        result["metrics"].get("investors", 0),
        result["metrics"].get("relationships", 0),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
