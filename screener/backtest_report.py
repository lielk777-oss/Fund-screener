"""Read output/backtest/ and report how the model would have done.

python -m screener.backtest_report            # practice period only (before BACKTEST_TEST_START)
python -m screener.backtest_report --test     # the held-out test period only, pre-registered variants (run once)
"""
import os
import sys

import numpy as np
import pandas as pd

from . import config as C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BT = os.path.join(ROOT, "output", "backtest")
FAMILIES = list(C.WEIGHTS)


def load():
    panel = pd.read_csv(os.path.join(BT, "panel.csv.gz"), parse_dates=["date"])
    px = pd.read_csv(os.path.join(BT, "prices_monthly.csv.gz"), index_col=0, parse_dates=True)
    px.index.name, px.columns.name = None, None
    return panel, px


def forward_returns(px: pd.DataFrame, months: int) -> pd.DataFrame:
    """Total return over the next `months` month-ends. A ticker whose prices stop
    (delisted / acquired) is held at its last price: that return is kept, not dropped."""
    filled = px.ffill(limit=None)
    alive = px.notna()[::-1].cummax()[::-1]          # True until the last real price
    fwd = filled.shift(-months) / filled - 1
    fwd[~alive] = np.nan                              # no position after the stock is gone
    return fwd


def portfolio_series(sel: pd.DataFrame, fwd1: pd.DataFrame) -> pd.Series:
    """Equal-weight monthly return of the tickers in `sel` (date, ticker)."""
    out = {}
    for d, g in sel.groupby("date"):
        if d not in fwd1.index:
            continue
        r = fwd1.loc[d, [t for t in g["ticker"] if t in fwd1.columns]].dropna()
        if len(r):
            out[d] = r.mean()
    return pd.Series(out).sort_index()


def stats(r: pd.Series) -> dict:
    r = r.dropna()
    if r.empty:
        return {}
    eq = (1 + r).cumprod()
    yrs = len(r) / 12
    return {"months": len(r), "annual_return": eq.iloc[-1] ** (1 / yrs) - 1,
            "volatility": r.std() * np.sqrt(12), "max_drawdown": (eq / eq.cummax() - 1).min(),
            "worst_month": r.min(), "total": eq.iloc[-1] - 1}


def spearman(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    if m.sum() < 20:
        return np.nan
    return a[m].rank().corr(b[m].rank())


def rescore(panel, params=None, weights=None, transform=None):
    from .backtest import score_panel
    p = panel.drop(columns=["score", "rank", "peer_group"] + [f"{f}_score" for f in FAMILIES], errors="ignore")
    if transform:
        p = transform(p.copy())
    return score_panel(p, params, weights)


def variants():
    def sbc(p):
        p["fcf_yield"] = (p["fcf_ttm"] - p["sbc_ttm"].fillna(0)) / p["market_cap"]
        return p

    def caps(p):
        p.loc[p["incremental_roic_3y"] == 1.0, "incremental_roic_3y"] = np.nan
        p.loc[p["revenue_cagr_3y"] <= 0, "debt_vs_growth_3y"] = np.nan
        return p
    g25 = {"quality": 0.30, "value": 0.20, "momentum": 0.15, "resilience": 0.10, "growth": 0.25}
    return {"current model": {}, "growth weight 25%": {"weights": g25},
            "SBC-adjusted FCF yield": {"transform": sbc}, "growth caps fixed": {"transform": caps}}


def main(include_test=False):
    panel, px = load()
    split = pd.Timestamp(C.BACKTEST_TEST_START)
    panel = panel[panel["date"] >= split] if include_test else panel[panel["date"] < split]
    fwd1, fwd3, fwd12 = (forward_returns(px, m) for m in (1, 3, 12))
    lines = [f"# Backtest {'(TEST period only, pre-registered variants)' if include_test else '(practice period only)'}",
             f"{panel['date'].min().date()} .. {panel['date'].max().date()}, "
             f"{panel['date'].nunique()} month-ends, {panel['ticker'].nunique()} companies", ""]

    # benchmarks
    uni = panel[["date", "ticker"]]
    passed = panel[panel["exclusion_reason"].isna()][["date", "ticker"]]
    series = {"universe equal-weight": portfolio_series(uni, fwd1),
              "passed gates equal-weight": portfolio_series(passed, fwd1)}
    for b in C.BACKTEST_BENCHMARKS:
        if b in fwd1.columns:
            series[b] = fwd1[b].reindex(sorted(panel["date"].unique())).dropna()

    for name, kw in variants().items():
        if include_test and name not in C.BACKTEST_TEST_VARIANTS:
            continue
        sc = rescore(panel, kw.get("params"), kw.get("weights"), kw.get("transform"))
        for n in (C.TOP_N, C.HISTORY_TOP_N):
            series[f"{name}: top {n}"] = portfolio_series(sc[sc["rank"] <= n], fwd1)
        if name == "current model":
            base = sc
    lines += ["## Returns (monthly rebalance, equal weight, no trading costs)", "",
              "| portfolio | annual | volatility | max drawdown | worst month | months beating universe |",
              "|---|---|---|---|---|---|"]
    uni_r = series["universe equal-weight"]
    for k, r in series.items():
        s = stats(r)
        if not s:
            continue
        beat = (r - uni_r.reindex(r.index)).dropna()
        lines.append(f"| {k} | {s['annual_return']:.1%} | {s['volatility']:.1%} | {s['max_drawdown']:.1%} | "
                     f"{s['worst_month']:.1%} | {(beat > 0).mean():.0%} |")

    # turnover of the top 25
    tops = base[base["rank"] <= C.TOP_N].groupby("date")["ticker"].apply(set).sort_index()
    turn = [len(a - b) / C.TOP_N for b, a in zip(tops.values[:-1], tops.values[1:])]
    lines += ["", f"Top {C.TOP_N} monthly turnover: {np.mean(turn):.0%} of names replaced per month "
              f"(at ~0.2% per trade side this costs about {np.mean(turn) * 12 * 0.004:.1%} a year)."]

    # deciles of the score: does a higher score mean a higher return?
    def long(f, name):
        return f.rename_axis(index="date", columns="ticker").stack().rename(name).reset_index()
    b = base.merge(long(fwd3, "fwd3"), on=["date", "ticker"], how="left")
    b = b.merge(long(fwd12, "fwd12"), on=["date", "ticker"], how="left")
    b["decile"] = b.groupby("date")["score"].transform(lambda s: pd.qcut(s.rank(method="first"), 10, labels=False) + 1)
    dec = b.groupby(["date", "decile"])[["fwd3", "fwd12"]].mean().groupby("decile").mean()
    lines += ["", "## Return by score decile (10 = highest score)", "",
              "| decile | avg next 3 months | avg next 12 months |", "|---|---|---|"]
    for d, r in dec.iterrows():
        lines.append(f"| {int(d)} | {r['fwd3']:.2%} | {r['fwd12']:.2%} |")

    # information coefficient per family
    lines += ["", "## Does each family predict returns? (rank correlation with next-3-month return)", "",
              "| family / score | average IC | months positive | t-stat (rough) |", "|---|---|---|---|"]
    for col in [f"{f}_score" for f in FAMILIES] + ["score"]:
        ic = b.groupby("date").apply(lambda g: spearman(g[col], g["fwd3"])).dropna()
        t = ic.mean() / ic.std() * np.sqrt(len(ic) / 3) if len(ic) > 3 and ic.std() > 0 else np.nan
        lines.append(f"| {col} | {ic.mean():.3f} | {(ic > 0).mean():.0%} | {t:.1f} |")
    lines += ["", "t-stat is divided by sqrt(3) for overlapping 3-month windows; above ~2 is a signal, below ~1 is noise."]

    # survivorship
    sp = os.path.join(BT, "survivorship.csv")
    if os.path.exists(sp):
        sv = pd.read_csv(sp)
        lines += ["", f"## Survivorship", "", f"Large filers (revenue > ${C.BACKTEST_SURVIVOR_MIN_REVENUE/1e6:.0f}M) "
                  f"that are not listed today and so have no prices: median {sv['missing_large_filers'].median():.0f} per quarter-end. "
                  "Their returns are missing from every portfolio above; failures among them make the results look better than they were."]
    name = "report_test.md" if include_test else "report_practice.md"
    with open(os.path.join(BT, name), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main(include_test="--test" in sys.argv)
