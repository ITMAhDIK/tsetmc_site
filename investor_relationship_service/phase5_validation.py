"""Phase 5 statistical validation for the Phase 4 co-investment graph.

All reported metrics are empirical diagnostics on declared synthetic truth or
unlabelled real-data review samples. They are not calibrated probabilities.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sqlite3
from pathlib import Path
from typing import Any

from .overlap_engine import build_co_investment_relationships


def _position(investor: str, instrument: str, observed: str, **extra: Any) -> dict[str, Any]:
    scheme, raw_id = investor.split(":", 1)
    numeric_id = int(raw_id) if raw_id.isdigit() else 0
    row = {
        "investor_key": investor, "id_scheme": scheme,
        "shareholder_id": numeric_id, "ins_code": instrument,
        "as_of_date": observed, "shares": 100,
        "identity_status": "stable_source_share_id",
        "identity_confidence": 1.0,
        "shares_change_status": "sidecar_missing_or_duplicate",
        "source_row_id": f"{investor}|{instrument}|{observed}",
        "source_id_scheme": scheme, "source_shareholder_id": numeric_id,
        "sector_code": "SYNTH",
    }
    row.update(extra)
    return row


def _universe(codes: set[str]) -> dict[str, dict[str, str]]:
    return {code: {"symbol": code, "market": "TSE",
                   "kind": "ordinary_equity", "decision": "eligible"}
            for code in codes}


def _run(rows: list[dict[str, Any]], codes: set[str], **kwargs: Any):
    return build_co_investment_relationships(
        rows, eligible_instruments=_universe(codes),
        as_of_date=kwargs.pop("as_of_date", "2040-12-31"),
        min_common_companies=kwargs.pop("min_common_companies", 2),
        min_shared_dates=kwargs.pop("min_shared_dates", 2),
        **kwargs,
    )


def _edge_set(edges: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(edge["investor_a"], edge["investor_b"]) for edge in edges}


def _pair_metrics(edges: set[tuple[str, str]], truth: set[tuple[str, str]],
                  population: list[str]) -> dict[str, Any]:
    all_pairs = len(population) * (len(population) - 1) // 2
    tp = len(edges & truth)
    fp = len(edges - truth)
    fn = len(truth - edges)
    tn = max(0, all_pairs - tp - fp - fn)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    return {
        "true_positive": tp, "false_positive": fp,
        "false_negative": fn, "true_negative": tn,
        "precision": precision, "recall": recall,
        "false_positive_rate": fpr,
        "false_discovery_rate": fp / (tp + fp) if tp + fp else 0.0,
        "candidate_edge_count": len(edges),
        "possible_pair_count": all_pairs,
    }


def _synthetic(seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    dates = [f"2026-01-{day:02d}" for day in (2, 5, 9, 14, 20, 27)]
    rows: list[dict[str, Any]] = []
    codes: set[str] = set()
    investors = [f"share_id:{i}" for i in range(1, 25)]
    truth: set[tuple[str, str]] = set()
    planted = [(investors[i], investors[i + 1]) for i in range(0, 12, 2)]
    truth.update(tuple(sorted(pair)) for pair in planted)

    # Six planted pairs share two distinct companies on four exact dates.
    for pair_index, (left, right) in enumerate(planted):
        for company_index in range(2):
            code = f"PLANTED_{pair_index}_{company_index}"
            codes.add(code)
            for day in dates[:4]:
                rows.append(_position(left, code, day))
                rows.append(_position(right, code, day))

    # Negative controls draw random portfolios from a shared 20-company pool.
    # Accidental overlaps are therefore possible and measurable; they are not
    # artificially forced to be disjoint. Each control's dates are sampled
    # independently for every company.
    control_universe = [f"CONTROL_POOL_{index:02d}" for index in range(20)]
    codes.update(control_universe)
    for investor in investors[12:]:
        selected_companies = rng.sample(control_universe, 3)
        for code in selected_companies:
            selected_days = sorted(rng.sample(dates, 3))
            for day in selected_days:
                rows.append(_position(investor, code, day))

    return {"rows": rows, "codes": codes, "investors": investors,
            "truth": truth, "dates": dates, "planted": planted}


def run_synthetic_validation(*, seed: int = 20261203, repetitions: int = 20) -> dict[str, Any]:
    if repetitions < 1 or repetitions > 500:
        raise ValueError("repetitions must be between 1 and 500")
    trials = []
    for trial in range(repetitions):
        data = _synthetic(seed + trial)
        rows, codes = data["rows"], data["codes"]
        baseline_edges, _, baseline_metrics = _run(rows, codes)
        baseline_set = _edge_set(baseline_edges)
        baseline = _pair_metrics(baseline_set, data["truth"], data["investors"])
        ranked = sorted(baseline_edges, key=lambda edge: (-float(edge["score"]), edge["investor_a"], edge["investor_b"]))
        relevance = [1 if (edge["investor_a"], edge["investor_b"]) in data["truth"] else 0 for edge in ranked]
        for k in (3, 6, 10):
            top = relevance[:k]
            baseline[f"precision_at_{k}"] = sum(top) / min(k, len(relevance))
            dcg = sum(value / math.log2(index + 2) for index, value in enumerate(top))
            ideal = sum(1 / math.log2(index + 2) for index in range(min(k, len(data["truth"]))))
            baseline[f"ndcg_at_{k}"] = dcg / ideal if ideal else 0.0

        # Null control: independently shift each investor's complete timeline.
        # This preserves within-investor spacing and portfolio membership but
        # destroys shared calendar-time alignment.
        shuffled = []
        for row in rows:
            offset = random.Random(seed * 1009 + trial * 97 + int(row["shareholder_id"])).randint(90, 900)
            from datetime import date, timedelta
            shifted = date.fromisoformat(row["as_of_date"]) + timedelta(days=offset)
            copy = dict(row)
            copy["as_of_date"] = shifted.isoformat()
            copy["source_row_id"] = f"permuted:{row['source_row_id']}"
            shuffled.append(copy)
        shuffled_edges, _, _ = _run(shuffled, codes)
        shuffled_set = _edge_set(shuffled_edges)
        null_report = _pair_metrics(shuffled_set, data["truth"], data["investors"])

        # Common-name / unstable-ID negative: it must never add a graph node or edge.
        name_rows = rows + [
            _position("name:شرکت سرمایه گذاری مشترک", code, day)
            for code in sorted(codes)[:2] for day in data["dates"][:3]
        ]
        name_edges, name_nodes, name_metrics = _run(name_rows, codes)
        name_invariant = _edge_set(name_edges) == baseline_set and all(
            not key.startswith("name:") for key in name_nodes
        )

        # Extra price fields and a 10x share-count change cannot create a new edge:
        # the Phase 4 co-presence model does not consume market prices or share size.
        price_rows = []
        price_rng = random.Random(seed + trial + 73001)
        for row in rows:
            copy = dict(row)
            copy["close_price"] = price_rng.uniform(1, 1_000_000)
            copy["market_value"] = copy["shares"] * copy["close_price"]
            copy["shares"] = copy["shares"] * (10 if row["ins_code"].endswith("_0") else 1)
            price_rows.append(copy)
        price_edges, _, _ = _run(price_rows, codes)
        price_invariant = _edge_set(price_edges) == baseline_set

        # Corporate-action guard: removing one shared date cannot create evidence.
        action_code = sorted(code for code in codes if code.startswith("PLANTED_"))[0]
        action_date = data["dates"][0]
        action_edges, _, action_metrics = _run(
            rows, codes, corporate_action_dates={action_code: {
                __import__("datetime").date.fromisoformat(action_date)}},
            corporate_action_guard_days=0,
        )
        action_set = _edge_set(action_edges)
        corporate_action_safe = action_set.issubset(baseline_set)

        # Missingness stress: deterministically remove 15% of observations.
        missing_rng = random.Random(seed + trial + 44001)
        incomplete = [row for row in rows if missing_rng.random() >= 0.15]
        incomplete_edges, _, incomplete_metrics = _run(incomplete, codes)
        incomplete_set = _edge_set(incomplete_edges)
        stability = (len(incomplete_set & baseline_set) / len(baseline_set)
                     if baseline_set else 1.0)

        trials.append({
            "seed": seed + trial,
            "baseline": baseline,
            "temporal_permutation_null": null_report,
            "temporal_permutation_edge_count": len(shuffled_set),
            "baseline_edge_retention_after_missingness": stability,
            "incomplete_edge_count": len(incomplete_set),
            "common_name_identity_invariant": name_invariant,
            "price_and_share_scale_invariant": price_invariant,
            "corporate_action_cannot_add_edges": corporate_action_safe,
            "baseline_engine_metrics": dict(baseline_metrics),
            "name_rejection_metrics": dict(name_metrics),
            "corporate_action_metrics": dict(action_metrics),
            "incomplete_engine_metrics": dict(incomplete_metrics),
        })

    def mean(path):
        values = []
        for trial in trials:
            item = trial
            for key in path:
                item = item[key]
            values.append(float(item))
        return sum(values) / len(values) if values else 0.0

    return {
        "schema_version": 1,
        "validation_id": "phase5_synthetic_co_investment_v1",
        "seed": seed,
        "repetitions": repetitions,
        "truth_definition": "Six predeclared investor pairs share two distinct companies on four exact dates; remaining investors are negative controls drawing random portfolios from a shared company pool, allowing accidental overlaps.",
        "aggregate": {
            "mean_precision": mean(("baseline", "precision")),
            "mean_recall": mean(("baseline", "recall")),
            "mean_false_positive_rate": mean(("baseline", "false_positive_rate")),
            "mean_false_discovery_rate": mean(("baseline", "false_discovery_rate")),
            "mean_precision_at_6": mean(("baseline", "precision_at_6")),
            "mean_ndcg_at_6": mean(("baseline", "ndcg_at_6")),
            "mean_temporal_null_false_positive_rate": mean(("temporal_permutation_null", "false_positive_rate")),
            "mean_temporal_null_edge_count": mean(("temporal_permutation_edge_count",)),
            "mean_missingness_edge_retention": mean(("baseline_edge_retention_after_missingness",)),
            "common_name_identity_invariant_all_trials": all(t["common_name_identity_invariant"] for t in trials),
            "price_and_share_scale_invariant_all_trials": all(t["price_and_share_scale_invariant"] for t in trials),
            "corporate_action_safe_all_trials": all(t["corporate_action_cannot_add_edges"] for t in trials),
        },
        "trials": trials,
        "interpretation": [
            "Metrics are conditional on this explicitly constructed synthetic population and its planted labels.",
            "Temporal permutation is a negative-control experiment, not a calibrated statistical null distribution.",
            "False-positive rates on synthetic controls are not estimates of real-market false-positive rates.",
            "Price and share-count invariance is expected because Phase 4 models disclosed co-presence, not valuation or transaction size.",
            "Corporate-action exclusions may remove true edges; the safety criterion is that they do not create new ones.",
            "Missingness retention is a sensitivity diagnostic, not proof that missing disclosures are random.",
            "No probability calibration, p-value, causal claim, or social-relationship claim is produced.",
        ],
    }


def build_manual_review_sample(graph_db: str, *, limit: int = 120, seed: int = 20261203) -> dict[str, Any]:
    if limit < 1 or limit > 5000:
        raise ValueError("limit must be between 1 and 5000")
    path = Path(graph_db).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"metadata", "co_investment_edges", "co_investment_evidence", "investor_nodes"}
        if not required.issubset(tables):
            raise ValueError(f"graph database missing tables: {sorted(required - tables)}")
        rows = conn.execute("""
            SELECT e.*, a.display_name AS investor_a_name,
                   b.display_name AS investor_b_name
            FROM co_investment_edges e
            LEFT JOIN investor_nodes a ON a.investor_key=e.investor_a
            LEFT JOIN investor_nodes b ON b.investor_key=e.investor_b
            ORDER BY e.score DESC, e.investor_a, e.investor_b
        """).fetchall()
        bins = {"0-39": [], "40-59": [], "60-79": [], "80-100": []}
        for row in rows:
            score = float(row["score"])
            key = "0-39" if score < 40 else "40-59" if score < 60 else "60-79" if score < 80 else "80-100"
            bins[key].append(dict(row))
        rng = random.Random(seed)
        selected = []
        # Shuffle within each non-empty score band, then allocate one item per
        # band per round. This respects small limits (including limit=1) and
        # redistributes unused capacity when a band has fewer edges.
        active_bins = []
        for key, items in bins.items():
            rng.shuffle(items)
            if items:
                active_bins.append((key, items))
        offsets = {key: 0 for key, _ in active_bins}
        while len(selected) < limit and active_bins:
            progressed = False
            for key, items in active_bins:
                offset = offsets[key]
                if offset < len(items) and len(selected) < limit:
                    selected.append(dict(items[offset]))
                    offsets[key] += 1
                    progressed = True
            if not progressed:
                break
        review_items = []
        for edge in selected[:limit]:
            evidence = conn.execute("""
                SELECT company_key, family_id, instrument_codes_json,
                       sector_codes_json, shared_dates_json, shared_observations_json,
                       shared_date_count, company_investor_prevalence, rarity_weight
                FROM co_investment_evidence
                WHERE investor_a=? AND investor_b=?
                ORDER BY rarity_weight DESC, company_key
            """, (edge["investor_a"], edge["investor_b"])).fetchall()
            review_items.append({
                "investor_a": edge["investor_a"], "investor_b": edge["investor_b"],
                "investor_a_display_name": edge["investor_a_name"],
                "investor_b_display_name": edge["investor_b_name"],
                "score": edge["score"],
                "evidence_confidence": edge["evidence_confidence"],
                "identity_confidence": edge["identity_confidence"],
                "common_company_count": edge["common_company_count"],
                "shared_observation_dates": edge["shared_observation_dates"],
                "overlap_start_date": edge["overlap_start_date"],
                "overlap_end_date": edge["overlap_end_date"],
                "review_stratum": next(k for k, v in bins.items()
                                       if any(x["investor_a"] == edge["investor_a"] and
                                              x["investor_b"] == edge["investor_b"] for x in v)),
                "evidence": [{
                    "company_key": item["company_key"], "family_id": item["family_id"],
                    "instrument_codes": json.loads(item["instrument_codes_json"]),
                    "sector_codes": json.loads(item["sector_codes_json"]),
                    "shared_dates": json.loads(item["shared_dates_json"]),
                    "shared_observations": json.loads(item["shared_observations_json"]),
                    "shared_date_count": item["shared_date_count"],
                    "company_investor_prevalence": item["company_investor_prevalence"],
                    "rarity_weight": item["rarity_weight"],
                } for item in evidence],
                "review_status": "unreviewed",
                "review_label": None,
                "reviewer": None,
                "review_notes": None,
                "label_semantics": "Label co-investment evidence quality only; do not label friendship, coordination, or beneficial ownership without separate evidence.",
            })
        return {
            "schema_version": 1, "review_sample_seed": seed,
            "source_graph_edge_count": len(rows),
            "requested_sample_size": limit, "actual_sample_size": len(review_items),
            "sampling": "Deterministic random sampling within score strata; this is a review queue, not a probability sample unless inclusion weights are later calculated.",
            "score_strata_population": {key: len(value) for key, value in bins.items()},
            "review_items": review_items,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 5 statistical validation and manual review tools")
    parser.add_argument("--synthetic", action="store_true", help="run deterministic planted-truth experiments")
    parser.add_argument("--seed", type=int, default=20261203)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--graph-db", help="read-only Phase 4 graph SQLite database")
    parser.add_argument("--review-output", help="write stratified manual-review JSON")
    parser.add_argument("--review-limit", type=int, default=120)
    parser.add_argument("--output", help="write synthetic validation JSON")
    args = parser.parse_args()
    if args.synthetic:
        report = run_synthetic_validation(seed=args.seed, repetitions=args.repetitions)
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).parent.mkdir(parents=True, exist_ok=True)
            Path(args.output).write_text(rendered, encoding="utf-8")
        print(rendered)
    if args.graph_db:
        if not args.review_output:
            parser.error("--graph-db requires --review-output")
        report = build_manual_review_sample(args.graph_db, limit=args.review_limit, seed=args.seed)
        Path(args.review_output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.review_output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k != "review_items"}, ensure_ascii=False, indent=2))
    if not args.synthetic and not args.graph_db:
        parser.error("select --synthetic and/or --graph-db")


if __name__ == "__main__":
    main()
