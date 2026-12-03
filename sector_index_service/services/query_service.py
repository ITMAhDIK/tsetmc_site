"""Pure query orchestration and return/aggregation helpers for the Sector Index API."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from math import prod


VARIANTS = {
    "sector_cap_price": {"weighting": "market_cap", "return_method": "price_return",
                         "display_name": "Market-cap-weighted price index"},
    "sector_equal_price": {"weighting": "equal", "return_method": "price_return",
                           "display_name": "Equal-weighted price index"},
    "sector_cap_total_return": {"weighting": "market_cap", "return_method": "total_return",
                                "display_name": "Market-cap-weighted total-return index"},
    "sector_equal_total_return": {"weighting": "equal", "return_method": "total_return",
                                  "display_name": "Equal-weighted total-return index"},
}


def period_start(latest_date: str, period: str) -> str:
    day = date.fromisoformat(latest_date)
    offsets = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 90,
               "six_month": 182, "yearly": 365}
    if period == "ytd":
        return date(day.year, 1, 1).isoformat()
    if period not in offsets:
        raise ValueError("unsupported performance period")
    return (day - timedelta(days=offsets[period])).isoformat()


def performance_summary(rows: list[dict], latest: dict | None) -> dict:
    periods = ("daily", "weekly", "monthly", "quarterly", "six_month", "ytd", "yearly")
    if not latest or latest["quality_status"] != "valid":
        return {key: None for key in periods}
    valid = [row for row in rows if row["quality_status"] == "valid"]
    result = {}
    for period in periods:
        cutoff = period_start(latest["date"], period)
        prior = next((row for row in reversed(valid) if row["date"] <= cutoff), None)
        result[period] = (
            latest["value"] / prior["value"] - 1
            if prior and prior["value"] else None
        )
    return result


def aggregate_history(rows, interval):
    if interval == "daily":
        return rows
    buckets = defaultdict(list)
    for row in rows:
        day = date.fromisoformat(row["date"])
        key = day.strftime("%G-W%V") if interval == "weekly" else day.strftime("%Y-%m")
        buckets[key].append(row)
    result = []
    for key in sorted(buckets):
        group = buckets[key]
        valid_rows = [row for row in group if row["quality_status"] == "valid"]
        last = (valid_rows[-1] if valid_rows else group[-1]).copy()
        daily_returns = [x["daily_return"] for x in group if x["daily_return"] is not None]
        period_is_valid = len(valid_rows) == len(group)
        last["period_return"] = (
            prod(1 + value for value in daily_returns) - 1
            if daily_returns and period_is_valid else None
        )
        last["period"] = key
        last["observations_in_period"] = len(group)
        last["data_quality_flags"] = sorted({
            x["quality_status"] for x in group if x["quality_status"] != "valid"
        })
        result.append(last)
    return result


def compare_series(rows, index_ids, normalization):
    by_id = {index_id: {} for index_id in index_ids}
    for row in rows:
        by_id[row["index_id"]][row["date"]] = row
    date_sets = [
        {day for day, row in by_id[index_id].items() if row["quality_status"] == "valid"}
        for index_id in index_ids
    ]
    common_dates = sorted(set.intersection(*date_sets)) if date_sets else []
    all_dates = sorted(set.union(*date_sets)) if date_sets else []
    output = {}
    for index_id in index_ids:
        values = []
        base = by_id[index_id][common_dates[0]]["value"] if common_dates else None
        for day in all_dates:
            row = by_id[index_id].get(day)
            if row is None:
                values.append({"date": day, "value": None, "quality_status": "missing",
                               "constituent_count": None})
                continue
            value = row["value"]
            if normalization == "base_100":
                value = value / base * 100 if base else None
            elif normalization == "percentage_return":
                value = (value / base - 1) * 100 if base else None
            values.append({"date": day, "value": value,
                           "quality_status": row["quality_status"],
                           "constituent_count": row["constituent_count"]})
        output[index_id] = {"observations": values}
    return {"common_dates": common_dates, "series": output}
