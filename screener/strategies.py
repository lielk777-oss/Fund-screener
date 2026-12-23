"""Pre-registered strategies, simulated on the backtest panel against SPY.

Defined in config (STRAT_*) before the first run. Every strategy is reported,
including the ones that lose. Costs and Israeli capital-gains tax are included.

python -m screener.strategies
"""
import os

import numpy as np
import pandas as pd

from . import config as C
from .backtest_report import BT, load


def signals(panel: pd.DataFrame) -> pd.DataFrame:
    """Momentum and quality ranks (0-1, higher better) within the large-cap universe."""
    u = panel[panel["exclusion_reason"].isna()].copy()
    u = u[u["date"].dt.month.isin(C.STRAT_REBALANCE_MONTHS)]
    u["mc_rank"] = u.groupby("date")["market_cap"].rank(ascending=False)
    u = u[u["mc_rank"] <= C.STRAT_UNIVERSE_SIZE].copy()
    g = u.groupby("date")
    u["mom"] = g["ret_12_1"].rank(pct=True)
    q = [g[k].rank(pct=True, ascending=(d > 0)) for k, d in C.STRAT_QUALITY.items()]
    u["qual"] = pd.concat(q, axis=1).mean(axis=1)
    u["qm"] = u[["mom", "qual"]].mean(axis=1)
    return u


def pick(u: pd.DataFrame, name: str) -> dict:
    """{date: [tickers]} for one strategy."""
    col = "mom" if name == "M" else "qm"
    held, out = [], {}
    for d, g in u.groupby("date"):
        g = g.dropna(subset=[col]).sort_values(col, ascending=False)
        ranked = list(g["ticker"])
        if name == "QM-B":
            keep = [t for t in held if t in ranked[:C.STRAT_BUFFER_RANK]]
            new = [t for t in ranked if t not in keep][:C.STRAT_HOLDINGS - len(keep)]
            held = keep + new
        else:
            held = ranked[:C.STRAT_HOLDINGS]
        out[d] = held
    return out


def simulate(picks: dict, px: pd.DataFrame, end: pd.Timestamp):
    """Monthly value path with costs and 25% tax on realized net gains (losses carried)."""
    filled = px.ffill()
    dates = sorted(picks)
    months = px.index[(px.index >= dates[0]) & (px.index <= end)]
    cash, lots = 1.0, {}                       # lots: ticker -> (shares, cost basis)
    carry, realized_year, year = 0.0, 0.0, dates[0].year
    path, turnover, taxes = {}, [], 0.0

    def value(d):
        return cash + sum(sh * filled.at[d, t] for t, (sh, _) in lots.items() if not np.isnan(filled.at[d, t]))

    def pay_tax():
        nonlocal cash, carry, realized_year, taxes
        net = realized_year + carry
        if net > 0:
            cash -= C.STRAT_TAX_RATE * net
            taxes += C.STRAT_TAX_RATE * net
            carry = 0.0
        else:
            carry = net
        realized_year = 0.0

    for d in months:
        if d.year != year:
            pay_tax()
            year = d.year
        if d in picks:
            v = value(d)
            want = picks[d] if isinstance(picks[d], dict) else {t: 1.0 for t in picks[d]}
            want = {t: w_ for t, w_ in want.items() if t in filled.columns and not np.isnan(filled.at[d, t])}
            tot = sum(want.values()) or 1.0
            weights = {t: w_ / tot for t, w_ in want.items()}
            target = list(weights)
            sold = 0.0
            for t in list(lots):
                if t not in target:
                    sh, basis = lots.pop(t)
                    p = filled.at[d, t]
                    proceeds = sh * p if not np.isnan(p) else 0.0
                    cash += proceeds * (1 - C.STRAT_COST_PER_SIDE)
                    realized_year += proceeds - basis
                    sold += proceeds
            v = value(d)
            bought = 0.0
            for t in target:
                w = v * weights[t]
                p = filled.at[d, t]
                cur = lots.get(t, (0.0, 0.0))
                diff = w - cur[0] * p          # rebalance to equal weight
                if diff > 0:
                    sh = diff * (1 - C.STRAT_COST_PER_SIDE) / p
                    lots[t] = (cur[0] + sh, cur[1] + diff)
                    cash -= diff
                    bought += diff
                elif diff < 0 and cur[0] > 0:
                    sh = -diff / p
                    frac = sh / cur[0]
                    realized_year += -diff - cur[1] * frac
                    lots[t] = (cur[0] - sh, cur[1] * (1 - frac))
                    cash += -diff * (1 - C.STRAT_COST_PER_SIDE)
                    sold += -diff
            turnover.append(sold / v if v > 0 else 0)
        path[d] = value(d)
    pay_tax()
    # liquidate at the end and pay tax, to compare with SPY held and sold at the end
    last = months[-1]
    gain = sum(sh * filled.at[last, t] - basis for t, (sh, basis) in lots.items()
               if not np.isnan(filled.at[last, t]))
    after_tax_end = path[last] - max(gain + carry, 0) * C.STRAT_TAX_RATE
    return pd.Series(path), after_tax_end, float(np.mean(turnover)) * 4, taxes


def insider_picks(u_all: pd.DataFrame, purchases: pd.DataFrame, name: str, window=None, min_buyers=None,
                  min_value=None, score_min=0.5, rng=None) -> dict:
    """{date: {ticker: weight}}: cluster buys in the window; empty slots in SPY.
    rng: placebo – replace the insider names by the same number of random names
    from the same pool (top of the model score)."""
    window = window or C.INSIDER_WINDOW_DAYS
    min_buyers = min_buyers or C.INSIDER_MIN_BUYERS
    min_value = C.INSIDER_MIN_VALUE if min_value is None else min_value
    out = {}
    pur = purchases[purchases["value"] <= C.INSIDER_MAX_FILING_VALUE].copy()
    pur["filing_date"] = pd.to_datetime(pur["filing_date"])
    last_data = pur["filing_date"].max()
    for d, g in u_all.groupby("date"):
        lo = d - pd.Timedelta(days=window)
        if lo >= last_data:          # SEC has not published this period yet: no signal
            continue
        w = pur[(pur["filing_date"] > lo) & (pur["filing_date"] <= d)]
        mc = g.set_index("cik")["market_cap"]
        w = w[w["value"] <= C.INSIDER_MAX_VALUE_TO_MCAP * w["issuer_cik"].map(mc).fillna(float("inf"))]
        if w.empty:
            out[d] = {"SPY": 1.0}
            continue
        agg = w.groupby("issuer_cik").agg(value=("value", "sum"),
                                          buyers=("buyers", lambda s: len(set(";".join(s).split(";")))))
        agg = agg[(agg["buyers"] >= min_buyers) & (agg["value"] >= min_value)]
        cand = g.merge(agg, left_on="cik", right_index=True)
        if name == "IB-Q":
            cand = cand[cand["score_pct"] >= score_min]
        cand = cand.assign(rel=cand["value"] / cand["market_cap"]).sort_values("rel", ascending=False)
        names = list(cand["ticker"].head(C.STRAT_HOLDINGS))
        if rng is not None:
            pool = list(g.loc[g["score_pct"] >= score_min, "ticker"])
            names = list(rng.choice(pool, size=min(len(names), len(pool)), replace=False)) if names else []
        n = len(names)
        if n >= C.INSIDER_MIN_NAMES:
            out[d] = {t: 1.0 for t in names}
        else:
            wts = {t: 1.0 / C.INSIDER_MIN_NAMES for t in names}
            wts["SPY"] = (C.INSIDER_MIN_NAMES - n) / C.INSIDER_MIN_NAMES
            out[d] = wts
    return out


def summarize(path: pd.Series, after_tax_end: float):
    r = path.pct_change().dropna()
    yrs = len(r) / 12
    return {"annual (before final tax)": path.iloc[-1] ** (1 / yrs) - 1,
            "annual after all tax": after_tax_end ** (1 / yrs) - 1,
            "max drawdown": (path / path.cummax() - 1).min(),
            "volatility": r.std() * np.sqrt(12)}


def main():
    panel, px = load()
    u = signals(panel)
    end = px.index.max()
    rows = {}
    spy = px["SPY"].ffill()
    start = min(u["date"])
    s = spy[(spy.index >= start) & (spy.index <= end)]
    s = s / s.iloc[0]
    rows["SPY (buy and hold)"] = {**summarize(s, 1 + (s.iloc[-1] - 1) * (1 - C.STRAT_TAX_RATE)), "turnover/yr": 0.0}
    paths = {"SPY": s}
    names = list(C.STRAT_NAMES)
    ip = os.path.join(BT, "insider_purchases.csv.gz")
    picks_by = {}
    if os.path.exists(ip):
        purchases = pd.read_csv(ip)
        ua = panel[panel["exclusion_reason"].isna() & panel["date"].dt.month.isin(C.STRAT_REBALANCE_MONTHS)].copy()
        ua["score_pct"] = ua.groupby("date")["score"].rank(pct=True)
        for n_ in C.STRAT_INSIDER_NAMES:
            picks_by[n_] = insider_picks(ua, purchases, n_)
        names += list(C.STRAT_INSIDER_NAMES)
    for name in names:
        p = picks_by.get(name) or pick(u, name)
        end_n = end
        if name in picks_by:            # insider data stops: compare on the same window
            end_n = max(p) + pd.offsets.MonthEnd(3)
            if "SPY (same window as insider data)" not in rows:
                s2 = spy[(spy.index >= start) & (spy.index <= end_n)]
                s2 = s2 / s2.iloc[0]
                rows["SPY (same window as insider data)"] = {
                    **summarize(s2, 1 + (s2.iloc[-1] - 1) * (1 - C.STRAT_TAX_RATE)), "turnover/yr": 0.0}
                paths["SPY (insider window)"] = s2
        path, at_end, turn, _ = simulate(p, px, end_n)
        rows[name] = {**summarize(path, at_end), "turnover/yr": turn}
        paths[name] = path
    split = pd.Timestamp(C.BACKTEST_TEST_START)
    lines = ["# Strategy lab – pre-registered strategies vs SPY",
             f"{start.date()} .. {end.date()}, quarterly rebalance, {C.STRAT_HOLDINGS} stocks from the "
             f"{C.STRAT_UNIVERSE_SIZE} largest that pass the gates; costs {C.STRAT_COST_PER_SIDE:.1%} per side; "
             f"tax {C.STRAT_TAX_RATE:.0%} on realized gains.", "",
             "| strategy | annual (before final tax) | annual after all tax | max drawdown | volatility | turnover per year |",
             "|---|---|---|---|---|---|"]
    for k, v in rows.items():
        lines.append(f"| {k} | {v['annual (before final tax)']:.1%} | {v['annual after all tax']:.1%} | "
                     f"{v['max drawdown']:.1%} | {v['volatility']:.1%} | {v['turnover/yr']:.0%} |")
    lines += ["", "## By period (annual, before final tax)", "", "| strategy | 2015–2021 | 2022–2026 |", "|---|---|---|"]
    for k, pth in paths.items():
        a, b = pth[pth.index < split], pth[pth.index >= split - pd.offsets.MonthEnd(1)]
        ra = (a.iloc[-1] / a.iloc[0]) ** (12 / (len(a) - 1)) - 1
        rb = (b.iloc[-1] / b.iloc[0]) ** (12 / (len(b) - 1)) - 1
        lines.append(f"| {k} | {ra:.1%} | {rb:.1%} |")
    ex = pd.DataFrame(paths).pct_change().dropna()
    lines += ["", "## Monthly excess over SPY", "", "| strategy | months beating SPY | worst 12 months vs SPY |", "|---|---|---|"]
    for k in names:
        e = ex[k] - ex["SPY"]
        roll = ((1 + ex[k]).rolling(12).apply(np.prod) - (1 + ex["SPY"]).rolling(12).apply(np.prod)).min()
        lines.append(f"| {k} | {(e > 0).mean():.0%} | {roll:.1%} |")
    for k, p_ in picks_by.items():
        full = sum(1 for v in p_.values() if "SPY" not in v)
        avg = np.mean([len([t for t in v if t != "SPY"]) for v in p_.values()])
        lines.append(f"\n{k}: {full} of {len(p_)} quarters fully in stocks; average {avg:.1f} stocks held.")
    with open(os.path.join(BT, "strategies.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    pd.DataFrame(paths).to_csv(os.path.join(BT, "strategy_paths.csv"), float_format="%.5g")
    print("\n".join(lines))




def robustness():
    """IB-Q: neighbourhood of settings, rebalance timing, and a random-pick placebo.
    All results are reported together; none is chosen."""
    import itertools
    panel, px = load()
    purchases = pd.read_csv(os.path.join(BT, "insider_purchases.csv.gz"))
    spy = px["SPY"].ffill()

    def universe(months):
        ua = panel[panel["exclusion_reason"].isna() & panel["date"].dt.month.isin(months)].copy()
        ua["score_pct"] = ua.groupby("date")["score"].rank(pct=True)
        return ua

    def after_tax(p):
        end_n = max(p) + pd.offsets.MonthEnd(3)
        path, at_end, _, _ = simulate(p, px, end_n)
        yrs = (len(path) - 1) / 12
        s_ = spy[(spy.index >= min(p)) & (spy.index <= end_n)]
        spy_end = 1 + (s_.iloc[-1] / s_.iloc[0] - 1) * (1 - C.STRAT_TAX_RATE)
        return at_end ** (1 / yrs) - 1, spy_end ** (1 / yrs) - 1

    lines = ["# IB-Q robustness", ""]
    ua = universe(C.STRAT_REBALANCE_MONTHS)
    grid = []
    for w, b, v, q in itertools.product((60, 90, 180), (2, 3), (50_000, 100_000, 250_000), (0.5, 2 / 3)):
        r, sp = after_tax(insider_picks(ua, purchases, "IB-Q", w, b, v, q))
        grid.append({"window": w, "min_buyers": b, "min_value": v, "score_top": f"{1 - q:.0%}", "annual": r, "spy": sp})
    g = pd.DataFrame(grid)
    g["excess"] = g["annual"] - g["spy"]
    lines += ["## 36 settings around the registered one (annual after all tax, vs SPY same window)", "",
              f"Beat SPY in {(g['excess'] > 0).sum()} of {len(g)}; median excess {g['excess'].median():+.1%}; "
              f"worst {g['excess'].min():+.1%}; best {g['excess'].max():+.1%}.", "",
              "| window | min buyers | min value | model top | annual | SPY | excess |", "|---|---|---|---|---|---|---|"]
    for r in g.itertuples():
        lines.append(f"| {r.window} | {r.min_buyers} | {r.min_value:,} | {r.score_top} | {r.annual:.1%} | {r.spy:.1%} | {r.excess:+.1%} |")
    lines += ["", "## Rebalance timing (registered settings)", "", "| months | annual | SPY | excess |", "|---|---|---|---|"]
    for months in ((3, 6, 9, 12), (1, 4, 7, 10), (2, 5, 8, 11)):
        r, sp = after_tax(insider_picks(universe(months), purchases, "IB-Q"))
        lines.append(f"| {months} | {r:.1%} | {sp:.1%} | {r - sp:+.1%} |")
    real, sp = after_tax(insider_picks(ua, purchases, "IB-Q"))
    rng = np.random.default_rng(0)
    plc = [after_tax(insider_picks(ua, purchases, "IB-Q", rng=rng))[0] for _ in range(200)]
    plc = np.array(plc)
    lines += ["", "## Placebo: same number of random stocks from the same top half of the model (200 runs)", "",
              f"IB-Q {real:.1%}; random: median {np.median(plc):.1%}, 5%-95% {np.percentile(plc, 5):.1%} .. "
              f"{np.percentile(plc, 95):.1%}; IB-Q beats {(plc < real).mean():.0%} of random runs; SPY {sp:.1%}."]
    with open(os.path.join(BT, "robustness.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    import sys
    robustness() if "--robust" in sys.argv else main()
