import pytest
from sector_index_service.engine.index_calculator import PriceObservation,calculate_sector_indices
from sector_index_service.engine.divisor_adjustment import adjust_divisor
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.corporate_action import CorporateAction,CorporateActionType

def o(day,code,close,shares):return PriceObservation(day,code,close,shares,"G1")
def cs(*codes):return [Constituent(c,"G1","2026-01-01") for c in codes]
def test_four_independent_series_share_base_date_and_base_value():
 rows=[o("2026-01-01","A",100,1000),o("2026-01-01","B",50,1000),o("2026-01-02","A",110,1000),o("2026-01-02","B",45,1000)]
 result=calculate_sector_indices("G1",rows,cs("A","B"),base_date="2026-01-01")
 assert len(result)==4 and {v[0].value for v in result.values()}=={1000.0}
 assert result["G1:sector_cap_price"][-1].value==pytest.approx(1000*155000/150000)
 assert result["G1:sector_equal_price"][-1].value==pytest.approx(1000)
 assert result["G1:sector_cap_price"] is not result["G1:sector_cap_total_return"]
def test_cash_dividend_affects_only_total_return_series():
 rows=[o("2026-01-01","A",100,1000),o("2026-01-02","A",95,1000)]
 a=CorporateAction("D1","A","2026-01-02",CorporateActionType.CASH_DIVIDEND,cash_dividend_per_share=5)
 r=calculate_sector_indices("G1",rows,cs("A"),[a],base_date="2026-01-01")
 assert r["G1:sector_cap_price"][-1].value==pytest.approx(950)
 assert r["G1:sector_cap_total_return"][-1].value==pytest.approx(1000)
 assert r["G1:sector_equal_total_return"][-1].value==pytest.approx(1000)
def test_split_does_not_create_artificial_return():
 rows=[o("2026-01-01","A",100,1000),o("2026-01-02","A",50,2000)]
 a=CorporateAction("S1","A","2026-01-02",CorporateActionType.STOCK_SPLIT,share_ratio_new_over_old=2)
 r=calculate_sector_indices("G1",rows,cs("A"),[a],base_date="2026-01-01")
 assert all(r[f"G1:{v}"][-1].value==pytest.approx(1000) for v in ("sector_cap_price","sector_equal_price","sector_cap_total_return","sector_equal_total_return"))
def test_divisor_adjustment_and_missing_data_fail_closed():
 assert adjust_divisor(100,100000,200000)==pytest.approx(200)
 rows=[o("2026-01-01","A",100,1000),o("2026-01-01","B",50,1000),o("2026-01-02","A",101,1000)]
 with pytest.raises(ValueError,match="missing active constituent"):calculate_sector_indices("G1",rows,cs("A","B"),base_date="2026-01-01")
def test_unverified_actions_are_rejected():
 rows=[o("2026-01-01","A",100,1000),o("2026-01-02","A",100,1000)]
 a=CorporateAction("U1","A","2026-01-02",CorporateActionType.SHARE_CHANGE,verified=False)
 with pytest.raises(ValueError,match="unverified corporate action"):calculate_sector_indices("G1",rows,cs("A"),[a],base_date="2026-01-01")
def test_equal_weight_rebalances_monthly_after_close():
 rows=[o("2026-01-30","A",100,1000),o("2026-01-30","B",100,1000),o("2026-01-31","A",110,1000),o("2026-01-31","B",100,1000),o("2026-02-02","A",110,1000),o("2026-02-02","B",110,1000)]
 r=calculate_sector_indices("G1",rows,cs("A","B"),base_date="2026-01-30")
 assert r["G1:sector_equal_price"][-1].value==pytest.approx(1000*1.05*1.05)


def test_generic_share_change_adjusts_divisor_but_does_not_masquerade_as_split():
 rows=[o("2026-01-01","A",100,1000),o("2026-01-02","A",90,1100)]
 action=CorporateAction("C1","A","2026-01-02",CorporateActionType.SHARE_CHANGE,share_ratio_new_over_old=1.1)
 result=calculate_sector_indices("G1",rows,cs("A"),[action],base_date="2026-01-01")
 assert result["G1:sector_cap_price"][-1].value==pytest.approx(900)
 assert result["G1:sector_equal_price"][-1].value==pytest.approx(900)
 assert result["G1:sector_cap_total_return"][-1].value==pytest.approx(900)


def test_unknown_corporate_action_taxonomy_is_rejected():
 with pytest.raises(ValueError,match="unsupported corporate action type"):
  CorporateAction("X1","A","2026-01-02","unclassified_share_change",share_ratio_new_over_old=1.2)
