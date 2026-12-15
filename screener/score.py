"""Hard gates and sector-relative 0-100 scoring."""
import numpy as np
import pandas as pd

from . import config as C


def share_count_suspect(m: dict):
    """Market cap far below what earnings/sales imply = wrong share count (multi-class)."""
    mc, ni, rev = m.get("market_cap"), m.get("net_income_ttm"), m.get("revenue_ttm")
    if not mc:
        return False
    if ni and ni > 0 and mc / ni < 1.5:
        return True
    return bool(rev and rev > 0 and mc / rev < 0.02)


def gate_regular(m: dict):
    """Return the first failed gate (Hebrew-friendly code) or None."""
    if share_count_suspect(m):
        return "share_count_suspect_check_manually"
    if (m.get("market_cap") or 0) < C.MIN_MARKET_CAP:
        return "market_cap_below_2B"
    if (m.get("avg_dollar_volume") or 0) < C.MIN_DOLLAR_VOLUME:
        return "liquidity_below_10M"
    if (m.get("annual_reports") or 0) < C.MIN_ANNUAL_REPORTS:
        return "less_than_5_years_of_reports"
    if (m.get("neg_ocf_years_5") or 0) >= C.GATE_NEG_OCF_YEARS:
        return "negative_operating_cash_flow_3_of_5_years"
    cov = m.get("interest_coverage")
    net_debt = (m.get("debt") or 0) - (m.get("cash_and_sti") or 0)
    # coverage matters only when the company actually carries net debt
    if cov is not None and cov < C.GATE_MIN_INTEREST_COVERAGE and net_debt > 0:
        return "interest_coverage_below_1.5"
    nde = m.get("net_debt_to_ebitda")
    if nde is not None and nde > C.GATE_MAX_NET_DEBT_EBITDA:
        return "net_debt_to_ebitda_above_4"
    eq = m.get("equity")
    if eq is not None and eq <= 0:
        ok = (cov is not None and cov >= C.NEG_EQUITY_EXCEPTION_MIN_COVERAGE
              and m.get("ocf_positive_all_5"))
        if not ok:
            return "negative_equity"
    else:
        de = m.get("debt_to_equity")
        if de is not None and de > C.GATE_MAX_DEBT_TO_EQUITY:
            return "debt_to_equity_above_2"
    z = m.get("altman_z")
    if z is not None and z < C.GATE_MIN_ALTMAN_Z:
        return "altman_z_distress_zone"
    bm, comps = m.get("beneish_m"), m.get("beneish_components") or 0
    if bm is not None and comps >= 5 and bm > C.GATE_MAX_BENEISH_M:
        return "beneish_m_manipulation_risk"
    if any(f.startswith("restatement_non_reliance") for f in m.get("filing_flags", [])):
        return "restatement_non_reliance_8K_4.02"
    return None


def gate_financial(m: dict):
    if share_count_suspect(m):
        return "share_count_suspect_check_manually"
    if (m.get("market_cap") or 0) < C.MIN_MARKET_CAP:
        return "market_cap_below_2B"
    if (m.get("avg_dollar_volume") or 0) < C.MIN_DOLLAR_VOLUME:
        return "liquidity_below_10M"
    if (m.get("annual_reports") or 0) < C.MIN_ANNUAL_REPORTS:
        return "less_than_5_years_of_reports"
    if (m.get("loss_years_5") or 0) >= 3:
        return "losses_3_of_5_years"
    if m.get("equity") is not None and m["equity"] <= 0:
        return "negative_equity"
    if any(f.startswith("restatement_non_reliance") for f in m.get("filing_flags", [])):
        return "restatement_non_reliance_8K_4.02"
    return None


def _pct(series: pd.Series, direction: int) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    r = s.rank(pct=True, method="average")
    if direction < 0:
        r = 1 - r + (1 / max(s.notna().sum(), 1))
    return (r * 100).clip(0, 100)


def score(df: pd.DataFrame, params: dict, weights: dict, group_col: str | None):
    """Add pct_<param>, <family>_score, score. Drops rows missing too many params."""
    df = df.copy()
    cols = [p for p in params if p in df.columns]
    for p in params:
        if p not in df.columns:
            df[p] = np.nan
    missing = df[list(params)].apply(pd.to_numeric, errors="coerce").isna().sum(axis=1)
    df["missing_params"] = missing
    df = df[missing <= C.MAX_MISSING_PARAMS].copy()
    if df.empty:
        return df
    groups = [("all", df.index)]
    df["peer_group"] = "all"
    if group_col:
        sizes = df[group_col].value_counts()
        big = set(sizes[sizes >= C.MIN_SECTOR_SIZE].index)
        df["_grp"] = df[group_col].where(df[group_col].isin(big), "_pooled")
        groups = list(df.groupby("_grp").groups.items())
        # small sectors are ranked against the whole universe; show it in the output
        df["peer_group"] = df["_grp"].where(df["_grp"] != "_pooled", "all (sector too small)")
    for p, (fam, direction) in params.items():
        col = pd.Series(np.nan, index=df.index)
        for g, ix in groups:
            if g == "_pooled":
                # small sectors are ranked against the whole universe
                full = _pct(df[p], direction)
                col.loc[ix] = full.loc[ix]
            else:
                col.loc[ix] = _pct(df.loc[ix, p], direction)
        df[f"pct_{p}"] = col.fillna(C.MISSING_PERCENTILE)
    for fam in weights:
        fcols = [f"pct_{p}" for p, (f, _) in params.items() if f == fam]
        df[f"{fam}_score"] = df[fcols].mean(axis=1)
    df["score"] = sum(df[f"{f}_score"] * w for f, w in weights.items()) / sum(weights.values())
    df["score"] = df["score"].round(1)
    df = df.drop(columns=["_grp"], errors="ignore")
    del cols
    return df.sort_values("score", ascending=False)
