"""Point-in-time correctness for the backtest. Offline."""
from datetime import date

import numpy as np
import pandas as pd

from screener import config as C
C.SEC_USER_AGENT = C.SEC_USER_AGENT or "test test@example.com"   # sec_data refuses to import without one
from screener import backtest as B  # noqa: E402
from screener.facts import Facts    # noqa: E402


def _cf():
    def e(val, end, filed, start=None, form="10-K"):
        r = {"val": val, "end": end, "filed": filed, "form": form, "accn": filed}
        if start:
            r["start"] = start
        return r
    rev = [e(100, "2019-12-31", "2020-02-20", "2019-01-01"),
           e(120, "2020-12-31", "2021-02-20", "2020-01-01"),
           e(999, "2019-12-31", "2021-02-20", "2019-01-01")]     # 2019 restated in the 2021 filing
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rev}}},
                      "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
                          {"val": 10, "end": "2020-02-01", "filed": "2020-02-20", "form": "10-K"},
                          {"val": 40, "end": "2021-02-01", "filed": "2021-02-20", "form": "10-K"}]}}}}}


def test_facts_as_of_hides_later_filings():
    f = Facts(_cf(), as_of=date(2020, 6, 30))
    assert f.annual(["Revenues"]) == {date(2019, 12, 31): 100.0}      # no 2020 year, no restatement
    assert f.shares_outstanding()[0] == 10
    now = Facts(_cf())
    assert now.annual(["Revenues"])[date(2019, 12, 31)] == 999.0      # today: latest filed value
    assert now.shares_outstanding()[0] == 40


def test_frame_as_of_undoes_later_splits():
    idx = pd.bdate_range("2020-01-01", "2020-12-31")
    # traded at 100 all year, 4:1 split on 2020-09-01 -> yfinance shows 25 before the split
    close = pd.Series(np.where(idx < "2020-09-01", 25.0, 25.0), index=idx)
    vol = pd.Series(np.where(idx < "2020-09-01", 400.0, 400.0), index=idx)   # adjusted volume
    df = pd.DataFrame({"Close": close, "Adj Close": close * 0.98, "Volume": vol})
    splits = pd.Series([4.0], index=pd.DatetimeIndex(["2020-09-01"]))
    before = B.frame_as_of(df, date(2020, 6, 30), splits)
    assert abs(before["Close"].iloc[-1] - 100.0) < 1e-9                       # the real traded price
    assert abs(before["Volume"].iloc[-1] - 100.0) < 1e-9                      # real share volume
    assert abs((before["Close"] * before["Volume"]).iloc[-1] - 25 * 400) < 1e-6   # dollar volume unchanged
    after = B.frame_as_of(df, date(2020, 12, 31), splits)
    assert abs(after["Close"].iloc[-1] - 25.0) < 1e-9
    assert B.frame_as_of(df, date(2019, 6, 30), splits) is None              # no prices yet


def test_month_ends_and_test_split():
    d = B.month_ends("2015-01-31", "2015-04-15")
    assert d == [date(2015, 1, 31), date(2015, 2, 28), date(2015, 3, 31)]
    assert C.BACKTEST_START < C.BACKTEST_TEST_START


def test_report_runs_on_synthetic_panel(tmp_path):
    from screener import backtest_report as R
    rng = np.random.default_rng(1)
    dates = B.month_ends("2016-01-31", "2018-12-31")
    rows = []
    for d in dates:
        for i in range(60):
            r = {"date": d.isoformat(), "ticker": f"T{i}", "cik": i, "sector": "Technology", "sic": 1,
                 "market_cap": 3e9, "avg_dollar_volume": 2e7, "price": 10, "revenue_ttm": 1e9,
                 "fcf_ttm": 1e8, "sbc_ttm": 1e7, "net_income_ttm": 1e8, "exclusion_reason": None}
            r.update({p: rng.normal() for p in C.PARAMS})
            rows.append(r)
    panel = pd.DataFrame(rows)
    sc = B.score_panel(panel)
    panel = panel.merge(sc[["date", "ticker", "score", "rank", "peer_group"] + [f"{f}_score" for f in C.WEIGHTS]],
                        on=["date", "ticker"], how="left")
    idx = pd.date_range("2015-12-31", "2019-12-31", freq="ME")
    px = pd.DataFrame({f"T{i}": 100 * np.cumprod(1 + rng.normal(0.005, 0.05, len(idx))) for i in range(60)}, index=idx)
    px.loc["2017-06-30":, "T3"] = np.nan          # a company that disappears
    panel.to_csv(tmp_path / "panel.csv.gz", index=False)
    px.to_csv(tmp_path / "prices_monthly.csv.gz")
    R.BT = str(tmp_path)
    R.main()
    text = (tmp_path / "report_practice.md").read_text()
    assert "current model: top 25" in text and "decile" in text
    fwd = R.forward_returns(px, 1)
    assert np.isnan(fwd.loc["2017-06-30", "T3"])     # no position once prices stop


def test_split_between_filing_and_price_date():
    splits = pd.Series([2.0], index=pd.DatetimeIndex(["2024-12-13"]))
    assert B.split_factor_between(splits, date(2024, 10, 31), date(2024, 12, 31)) == 2.0   # ETR-like case
    assert B.split_factor_between(splits, date(2025, 1, 31), date(2025, 2, 28)) == 1.0
    assert B.split_factor_between(splits, None, date(2025, 2, 28)) == 1.0
