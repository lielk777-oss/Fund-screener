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
            target = [t for t in picks[d] if t in filled.columns and not np.isnan(filled.at[d, t])]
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
            w = v / max(len(target), 1)
            bought = 0.0
            for t in target:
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
    for name in C.STRAT_NAMES:
        p = pick(u, name)
        path, at_end, turn, _ = simulate(p, px, end)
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
    for k in C.STRAT_NAMES:
        e = ex[k] - ex["SPY"]
        roll = ((1 + ex[k]).rolling(12).apply(np.prod) - (1 + ex["SPY"]).rolling(12).apply(np.prod)).min()
        lines.append(f"| {k} | {(e > 0).mean():.0%} | {roll:.1%} |")
    with open(os.path.join(BT, "strategies.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    pd.DataFrame(paths).to_csv(os.path.join(BT, "strategy_paths.csv"), float_format="%.5g")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
