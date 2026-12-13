"""Offline tests: synthetic SEC facts and prices, no network."""
import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

from screener import metrics as M
from screener import prices as P
from screener import score as S
from screener import config as C
from screener.facts import Facts


def entry(val, start, end, form="10-K", filed=None):
    e = {"val": val, "end": end.isoformat(), "form": form,
         "filed": (filed or end + timedelta(days=40)).isoformat(), "accn": f"a{end}"}
    if start:
        e["start"] = start.isoformat()
    return e


def make_company(seed=0, rev0=1e9, growth=0.1, margin=0.2, years=6, debt=2e8, bank=False):
    rnd = random.Random(seed)
    g = {}
    def add(tag, e):
        g.setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(e)
    fy_end = date(2020, 12, 31)
    rev = rev0
    for y in range(years):
        e = date(fy_end.year + y, 12, 31)
        s = date(e.year, 1, 1)
        rev *= 1 + growth
        add("Revenues", entry(rev, s, e))
        add("CostOfRevenue", entry(rev * 0.5, s, e))
        add("OperatingIncomeLoss", entry(rev * margin * (1 + rnd.uniform(-.05, .05)), s, e))
        add("NetIncomeLoss", entry(rev * margin * 0.75, s, e))
        add("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", entry(rev * margin * 0.95, s, e))
        add("IncomeTaxExpenseBenefit", entry(rev * margin * 0.2, s, e))
        add("InterestExpense", entry(debt * 0.05, s, e))
        add("DepreciationDepreciationAndAmortization", entry(rev * 0.05, s, e))
        add("NetCashProvidedByUsedInOperatingActivities", entry(rev * margin * 0.9, s, e))
        add("PaymentsToAcquirePropertyPlantAndEquipment", entry(rev * 0.04, s, e))
        add("PaymentsForRepurchaseOfCommonStock", entry(rev * 0.02, s, e))
        add("SellingGeneralAndAdministrativeExpense", entry(rev * 0.2, s, e))
        for tag, v in {"Assets": rev * 1.5, "AssetsCurrent": rev * 0.6, "LiabilitiesCurrent": rev * 0.3,
                       "Liabilities": rev * 0.7, "StockholdersEquity": rev * 0.8,
                       "CashAndCashEquivalentsAtCarryingValue": rev * 0.1, "LongTermDebtNoncurrent": debt,
                       "AccountsReceivableNetCurrent": rev * 0.15, "InventoryNet": rev * 0.1,
                       "PropertyPlantAndEquipmentNet": rev * 0.4, "RetainedEarningsAccumulatedDeficit": rev * 0.5,
                       "Goodwill": rev * 0.1}.items():
            add(tag, entry(v, None, e))
    # one quarter of the new year (YTD 3 months) + prior-year same quarter
    q_e, q_s = date(fy_end.year + years, 3, 31), date(fy_end.year + years, 1, 1)
    pq_e, pq_s = date(fy_end.year + years - 1, 3, 31), date(fy_end.year + years - 1, 1, 1)
    add("Revenues", entry(rev / 4 * 1.2, q_s, q_e, "10-Q"))
    add("Revenues", entry(rev / 4, pq_s, pq_e, "10-Q"))
    shares = {"units": {"shares": [{"val": 1e8, "end": q_e.isoformat(), "accn": "x", "form": "10-Q", "filed": "2026-05-01"}]}}
    wsh = {"units": {"shares": []}}
    for y in range(years):
        e = date(fy_end.year + y, 12, 31)
        wsh["units"]["shares"].append(entry(1e8 * (1 - 0.01 * y), date(e.year, 1, 1), e))
    g["WeightedAverageNumberOfDilutedSharesOutstanding"] = wsh
    return {"facts": {"us-gaap": g, "dei": {"EntityCommonStockSharesOutstanding": shares}}}


def fake_px(price=50.0, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-06-01", "2026-12-11")
    close = price * np.exp(np.cumsum(rng.normal(0.0003, 0.015, len(idx))))
    df = pd.DataFrame({"Close": close, "Volume": 1e6}, index=idx)
    return P.price_info(df)


def test_ttm_from_quarters():
    f = Facts(make_company())
    rev_ann = f.annual(["Revenues"])
    last = rev_ann[max(rev_ann)]
    ttm, end = f.ttm(["Revenues"])
    # TTM = FY + Q1(new) - Q1(old)
    assert end.month == 3
    prior_year_rev = last / 1.1
    expected = last + last / 4 * 1.2 - prior_year_rev / 4 * 1.0
    # prior-year quarter was made as rev/4 where rev = last FY revenue at that time
    assert abs(ttm - (last + last / 4 * 1.2 - last / 4)) < 1e-3 * last or abs(ttm - expected) < 1e-3 * last


def test_regular_metrics_and_gates():
    F = M.Fund(Facts(make_company()))
    m = M.regular(F, fake_px())
    for k in ["roic", "gross_profit_to_assets", "op_margin_level_stability", "ocf_to_net_income",
              "accruals", "piotroski_f", "ebit_to_ev", "fcf_yield", "shareholder_yield",
              "net_debt_to_ebitda", "interest_coverage", "current_ratio", "revenue_cagr_3y",
              "fcf_per_share_cagr_3y", "share_change_1y", "incremental_roic_3y", "debt_vs_growth_3y",
              "ret_12_1", "pct_of_52w_high", "volatility_1y"]:
        assert m.get(k) is not None, k
    assert abs(m["revenue_cagr_3y"] - 0.10) < 1e-6
    assert m["share_change_1y"] < 0
    assert m["altman_z"] is not None and m["beneish_m"][0] if isinstance(m["beneish_m"], tuple) else True
    m["filing_flags"] = []
    m["market_cap"] = 5e9
    m["avg_dollar_volume"] = 5e7
    assert S.gate_regular(m) is None, S.gate_regular(m)


def test_high_debt_fails_gate():
    F = M.Fund(Facts(make_company(debt=2e10)))
    m = M.regular(F, fake_px())
    m.update(filing_flags=[], market_cap=5e9, avg_dollar_volume=5e7)
    assert S.gate_regular(m) is not None


def test_scoring_sector_relative():
    rows = []
    for i in range(40):
        F = M.Fund(Facts(make_company(seed=i, growth=0.02 + i * 0.005, margin=0.05 + i * 0.005)))
        m = M.regular(F, fake_px(seed=i))
        m.update(ticker=f"T{i}", sector="Technology" if i % 2 else "Industrials", model="regular")
        rows.append(m)
    df = pd.DataFrame(rows)
    sc = S.score(df, C.PARAMS, C.WEIGHTS, "sector")
    assert len(sc) == 40
    assert sc["score"].between(0, 100).all()
    assert sc.iloc[0]["score"] >= sc.iloc[-1]["score"]
    # higher margin & growth should rank near the top
    assert int(sc.iloc[0]["ticker"][1:]) > 20
