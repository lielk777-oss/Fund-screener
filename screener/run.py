"""Nightly run: SEC data + prices -> gates -> scores -> files in output/.

python -m screener.run
"""
import json
import logging
import math
import os
import sys
import traceback
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from . import config as C
from . import metrics as M
from . import prices as P
from . import score as S
from . import sec_data as SD
from .facts import Facts
from .sectors import load_overrides, model_for, resolve_sector, sector_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "output", "latest")
HIST = os.path.join(ROOT, "output", "history")
WORK = os.environ.get("WORK_DIR", "/tmp/screener")
log = logging.getLogger("screener")

KEY_COLS = ["ticker", "name", "sector", "sector_source", "industry", "peer_group", "sic", "sic_description",
            "model", "score",
            "quality_score", "value_score", "momentum_score", "resilience_score", "growth_score",
            "market_cap", "pe_ttm", "ev_to_ebit", "ebit_to_ev", "fcf_yield", "shareholder_yield",
            "roic", "op_margin_level_stability", "operating_margin_ttm", "gross_profit_to_assets", "ocf_to_net_income", "accruals",
            "piotroski_f", "altman_z", "beneish_m", "net_debt_to_ebitda", "interest_coverage",
            "current_ratio", "debt_to_equity", "revenue_cagr_3y", "fcf_per_share_cagr_3y",
            "share_change_1y", "incremental_roic_3y", "debt_vs_growth_3y", "ev_ebit_vs_5y",
            "ret_12_1", "pct_of_52w_high", "volatility_1y", "avg_dollar_volume",
            "roe", "roa", "nim_proxy", "efficiency_ratio", "provision_to_loans", "loans_to_deposits",
            "price_to_tangible_book", "roe_to_ptbv", "price_to_book", "earnings_yield", "combined_ratio_proxy",
            "investment_yield", "bvps_cagr_3y", "ffo_yield", "ffo_payout", "ffo_per_share_cagr_3y",
            "revenue_ttm", "ebit_ttm", "net_income_ttm", "ocf_ttm", "fcf_ttm", "sbc_ttm", "debt", "cash_and_sti",
            "equity", "assets", "flags", "reaction_last_report", "last_report_date", "price",
            "price_date", "missing_params", "exclusion_reason", "cik"]


def setup_logging():
    os.makedirs(OUT, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    for h in (logging.FileHandler(os.path.join(OUT, "log.txt"), mode="w"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def assign_sectors(keep, tickers, summary):
    """Replace the SIC-based sector of each company by override/yfinance when available."""
    overrides = load_overrides(os.path.join(ROOT, C.SECTOR_OVERRIDES_FILE))
    try:
        prof = P.sector_profiles(tickers, os.path.join(ROOT, C.SECTOR_CACHE_FILE),
                                 C.SECTOR_CACHE_MAX_AGE_DAYS, C.SECTOR_RETRY_FAILED_DAYS,
                                 C.SECTOR_FETCH_WORKERS, C.SECTOR_FETCH_BUDGET_MINUTES)
    except Exception as e:   # never fail the run over sectors
        log.warning("sectors: yfinance lookup failed (%s); using SIC sectors", e)
        prof = {}
    for b in keep:
        yf_sec, yf_ind = prof.get(b["ticker"], (None, None))
        b["sector"], b["sector_source"] = resolve_sector(b["ticker"], b["sic"], yf_sec, overrides, C.YF_SECTOR_MAP)
        b["industry"] = yf_ind
    src = pd.Series([b["sector_source"] for b in keep]).value_counts().to_dict() if keep else {}
    summary["sector_sources"] = src
    log.info("sector sources: %s", src)


def main():
    setup_logging()
    today = date.today()
    os.makedirs(WORK, exist_ok=True)
    summary = {"run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stages": {}}

    tick = SD.tickers()
    subs = SD.Zip(SD.download(C.SEC_SUBMISSIONS_ZIP_URL, os.path.join(WORK, "submissions.zip")))
    facts = SD.Zip(SD.download(C.SEC_FACTS_ZIP_URL, os.path.join(WORK, "companyfacts.zip")))
    summary["stages"]["tickers"] = len(tick)

    excluded, keep = [], []
    # ---- pass 1: cheap filters, no prices yet ----
    for row in tick:
        cik = row["cik"]
        ss = SD.submission_summary(subs.get(cik), today)
        sic = ss.get("sic")
        base = {"ticker": row["ticker"], "name": row["name"], "cik": cik, "exchange": row["exchange"],
                "sic": sic, "sic_description": ss.get("sic_description"), "sector": sector_for(sic), "sector_source": "sic",
                "model": model_for(sic), "filing_flags": ss.get("filing_flags", []),
                "last_report_date": ss.get("last_report_date")}
        if base["model"] in ("excluded", "financial_other"):
            excluded.append({**base, "exclusion_reason": f"model_{base['model']}"})
            continue
        cf = facts.get(cik)
        if not cf or "us-gaap" not in cf.get("facts", {}):
            excluded.append({**base, "exclusion_reason": "no_us_gaap_xbrl"})
            continue
        try:
            F = M.Fund(Facts(cf))
        except Exception as e:
            excluded.append({**base, "exclusion_reason": f"parse_error:{e}"})
            continue
        if base["model"] == "regular":
            big = (F.rev_ttm or 0) >= C.PREFILTER_MIN_REVENUE
        else:
            big = (F.assets or 0) >= 1_000_000_000
        if not big:
            excluded.append({**base, "exclusion_reason": "too_small_prefilter"})
            continue
        if len(F.fy_ends) < C.MIN_ANNUAL_REPORTS:
            excluded.append({**base, "exclusion_reason": "less_than_5_years_of_reports"})
            continue
        if not F.shares:
            excluded.append({**base, "exclusion_reason": "no_share_count"})
            continue
        keep.append(base)
    summary["stages"]["after_prefilter"] = len(keep)
    log.info("after prefilter: %s", len(keep))

    # ---- prices ----
    px_all = P.download([b["ticker"] for b in keep])
    summary["stages"]["with_prices"] = len(px_all)

    # ---- sectors: override file -> yfinance -> SIC (see sectors.py) ----
    assign_sectors(keep, [t for t in px_all], summary)

    # ---- pass 2: full metrics ----
    rows = []
    for base in keep:
        t = base["ticker"]
        if t not in px_all:
            excluded.append({**base, "exclusion_reason": "no_price_data"})
            continue
        try:
            px = P.price_info(px_all[t])
            F = M.Fund(Facts(facts.get(base["cik"])))
            fn = {"regular": M.regular, "bank": M.bank, "insurance": M.insurer, "reit": M.reit}[base["model"]]
            m = fn(F, px)
        except Exception as e:
            log.warning("metrics failed for %s: %s", t, e)
            excluded.append({**base, "exclusion_reason": f"metrics_error:{type(e).__name__}"})
            continue
        m.update(base)
        m["price"] = px["price"]
        m["price_date"] = px["last_date"]
        if base.get("last_report_date"):
            try:
                m["reaction_last_report"] = px["reaction"](date.fromisoformat(base["last_report_date"]))
            except Exception:
                pass
        m["flags"] = ";".join(base["filing_flags"] + m.pop("data_flags", []))
        gate = S.gate_regular if base["model"] == "regular" else S.gate_financial
        m["filing_flags"] = base["filing_flags"]
        reason = gate(m)
        m["exclusion_reason"] = reason
        rows.append(m)
    allm = pd.DataFrame(rows)
    summary["stages"]["with_metrics"] = len(allm)

    # ---- score each model separately ----
    ranked = []
    specs = {"regular": (C.PARAMS, C.WEIGHTS, "sector"),
             "bank": (C.BANK_PARAMS, C.BANK_WEIGHTS, None),
             "insurance": (C.INS_PARAMS, C.INS_WEIGHTS, None),
             "reit": (C.REIT_PARAMS, C.REIT_WEIGHTS, None)}
    passed = allm[allm["exclusion_reason"].isna()] if len(allm) else allm
    for model, (params, weights, grp) in specs.items():
        sub = passed[passed["model"] == model]
        summary["stages"][f"passed_gates_{model}"] = int(len(sub))
        if sub.empty:
            continue
        sc = S.score(sub, params, weights, grp)
        dropped = set(sub.index) - set(sc.index)
        allm.loc[list(dropped), "exclusion_reason"] = "too_many_missing_parameters"
        ranked.append(sc)
    rk = pd.concat(ranked) if ranked else pd.DataFrame()
    summary["stages"]["ranked"] = int(len(rk))

    # ---- write files ----
    write_outputs(allm, rk, excluded, summary, today)
    log.info("done: %s ranked", len(rk))


def _cols(df):
    return [c for c in KEY_COLS if c in df.columns] + sorted(c for c in df.columns if c.startswith("pct_"))


def write_outputs(allm, rk, excluded, summary, today):
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(HIST, exist_ok=True)
    prev_path = os.path.join(OUT, "ranking.csv")
    prev_top = set()
    if os.path.exists(prev_path):
        try:
            p = pd.read_csv(prev_path)
            p = p[p["model"] == "regular"].nlargest(C.TOP_N, "score")
            prev_top = set(p["ticker"])
        except Exception:
            pass

    drop_fn = lambda df: df.drop(columns=[c for c in ("filing_flags",) if c in df.columns])
    if len(rk):
        rk = drop_fn(rk)
        rk[_cols(rk)].to_csv(prev_path, index=False, float_format="%.4g")
        rk[_cols(rk)].head(C.HISTORY_TOP_N).to_csv(
            os.path.join(HIST, f"{today.isoformat()}_top{C.HISTORY_TOP_N}.csv"), index=False, float_format="%.4g")
    if len(allm):
        allm = drop_fn(allm)
        allm[[c for c in KEY_COLS if c in allm.columns]].to_csv(
            os.path.join(OUT, "universe_metrics.csv"), index=False, float_format="%.4g")
    ex = pd.DataFrame(excluded)
    if len(ex):
        ex[["ticker", "name", "sector", "model", "exclusion_reason"]].to_csv(
            os.path.join(OUT, "excluded_before_metrics.csv"), index=False)

    # gate reason counts
    if len(allm):
        summary["gate_failures"] = allm["exclusion_reason"].value_counts().to_dict()
    summary["prefilter_exclusions"] = ex["exclusion_reason"].str.split(":").str[0].value_counts().to_dict() if len(ex) else {}
    if len(allm) and "price_date" in allm:
        summary["latest_price_date"] = str(allm["price_date"].max())

    # top report
    lines = [f"# Screen {today.isoformat()}", ""]
    if len(rk):
        reg = rk[rk["model"] == "regular"].head(C.TOP_N)
        now_top = set(reg["ticker"])
        summary["new_in_top"] = sorted(now_top - prev_top) if prev_top else []
        summary["left_top"] = sorted(prev_top - now_top) if prev_top else []
        lines += ["## Top regular companies", "",
                  "| # | ticker | name | sector | score | Q | V | M | R | G | flags |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i, r in enumerate(reg.itertuples(), 1):
            lines.append(f"| {i} | {r.ticker} | {r.name} | {r.sector} | {r.score:.1f} | "
                         f"{r.quality_score:.0f} | {r.value_score:.0f} | {r.momentum_score:.0f} | "
                         f"{r.resilience_score:.0f} | {r.growth_score:.0f} | {r.flags or ''} |")
        for model in ("bank", "insurance", "reit"):
            sub = rk[rk["model"] == model].head(5)
            if len(sub):
                lines += ["", f"## Top {model}", "", "| ticker | name | score | flags |", "|---|---|---|---|"]
                for r in sub.itertuples():
                    lines.append(f"| {r.ticker} | {r.name} | {r.score:.1f} | {r.flags or ''} |")
        lines += ["", f"New in top {C.TOP_N}: {', '.join(summary['new_in_top']) or '-'}",
                  f"Left top {C.TOP_N}: {', '.join(summary['left_top']) or '-'}"]
    # theme tables (e.g. cyber): where each name stands, or why it is out
    ex_reason = {r["ticker"]: r["exclusion_reason"] for r in excluded}
    if len(allm):
        ex_reason.update({r.ticker: r.exclusion_reason for r in allm.itertuples() if r.exclusion_reason})
    for theme, names in C.THEMES.items():
        lines += ["", f"## Theme: {theme}", "",
                  "| ticker | model rank | score | Q | V | M | R | G | status |", "|---|---|---|---|---|---|---|---|---|"]
        for t in names:
            hit = rk[rk["ticker"] == t] if len(rk) else rk
            if len(hit):
                r = hit.iloc[0]
                same = rk[rk["model"] == r["model"]]
                pos = int((same["score"] > r["score"]).sum()) + 1
                fam = [r.get(f"{f}_score") for f in ("quality", "value", "momentum", "resilience", "growth")]
                fam = ["" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0f}" for v in fam]
                lines.append(f"| {t} | {pos}/{len(same)} | {r['score']:.1f} | " + " | ".join(fam) + f" | ranked {r.get('flags') or ''} |")
            else:
                lines.append(f"| {t} | - | - | | | | | | {ex_reason.get(t, 'not in universe (foreign filer / IFRS / not listed)')} |")
    with open(os.path.join(OUT, "top.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(OUT, "run_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=2, default=str)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.error("RUN FAILED\n%s", traceback.format_exc())
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, "run_summary.json"), "w") as fh:
            json.dump({"run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "status": "failed", "error": traceback.format_exc()[-3000:]}, fh, indent=2)
        sys.exit(1)
