"""Read-only smoke test on the selected 147-workbook repository.

The selected fixture has no validated dividend ledger. It is suitable for a
price-index path smoke test only; total-return output must remain unsupported.
"""
import os
from pathlib import Path

import pytest

from sector_index_service.engine.index_calculator import (
    PriceObservation,
    TotalReturnDataUnavailable,
    calculate_price_indices,
    calculate_sector_indices,
)
from sector_index_service.models.constituent import Constituent

DATA = os.getenv("SECTOR_INDEX_TEST_DATA_DIR")
pytestmark = pytest.mark.skipif(not DATA, reason="selected GitHub test-data checkout is not configured")


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def test_selected_real_workbook_supports_price_indices_but_not_unvalidated_total_return():
    openpyxl = pytest.importorskip("openpyxl")
    root = Path(DATA)
    classification = openpyxl.load_workbook(
        root / "instrument_classification.xlsx", read_only=True, data_only=True
    )
    eligible = {}
    try:
        for sheet_name in ("Eligible_TSE", "Eligible_IFB"):
            if sheet_name not in classification.sheetnames:
                continue
            rows = classification[sheet_name].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                code = _text(record.get("ins_code"))
                group = _text(record.get("cgrValCot"))
                if code and group:
                    eligible[code] = group
    finally:
        classification.close()

    candidate = None
    for path in sorted(root.glob("*.xlsx")):
        if path.name == "instrument_classification.xlsx":
            continue
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            required = {"metadata", "company_history", "holdings_history", "corporate_actions"}
            if not required.issubset(workbook.sheetnames):
                continue
            rows = workbook["metadata"].iter_rows(values_only=True)
            metadata = {
                _text(row[0]): row[1] for row in rows if row and row[0] is not None
            }
            code = _text(metadata.get("ins_code"))
            group = eligible.get(code)
            if not group:
                continue

            shares = {}
            rows = workbook["company_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                count = _number(record.get("total_company_shares"))
                if day and count is not None and count > 0:
                    shares[day] = count

            prices = {}
            rows = workbook["holdings_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                price = _number(record.get("price"))
                if (
                    day and price is not None and price > 0
                    and _text(record.get("valuation_status")) == "ok"
                ):
                    old = prices.setdefault(day, price)
                    if abs(old - price) > max(0.01, abs(old) * 1e-8):
                        raise AssertionError(f"conflicting prices for {code} at {day}")
            aligned = sorted(set(shares) & set(prices))
            if len(aligned) >= 2:
                candidate = (
                    group, code,
                    [PriceObservation(day, code, prices[day], shares[day], group) for day in aligned],
                )
                break
        finally:
            workbook.close()

    assert candidate is not None, "No selected eligible workbook has two aligned observations"
    group, code, observations = candidate
    constituents = [Constituent(code, group, observations[0].date)]
    price_series = calculate_price_indices(
        group, observations, constituents, base_date=observations[0].date
    )
    assert set(price_series) == {
        f"{group}:sector_cap_price", f"{group}:sector_equal_price"
    }
    assert all(len(series) >= 2 for series in price_series.values())
    assert all(series[0].value == 1000 for series in price_series.values())
    assert all(row.value > 0 for series in price_series.values() for row in series)
    with pytest.raises(TotalReturnDataUnavailable):
        calculate_sector_indices(
            group, observations, constituents, base_date=observations[0].date
        )
