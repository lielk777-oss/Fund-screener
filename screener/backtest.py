"""Point-in-time backtest of the regular model.

For every month-end since config.BACKTEST_START the model is run as it would
have run on that day: only SEC facts filed by then (Facts(as_of=...)) and only
prices up to then, adjusted the way yfinance would have adjusted them then.
Output (output/backtest/):
  panel.csv.gz          every company in the size/liquidity universe on each date,
                        with parameters, gate result, family scores, score, rank
  prices_monthly.csv.gz total-return price (Adj Close) at each month-end
  survivorship.csv      large filers that are no longer listed (no prices: bias)
  summary.json

python -m screener.backtest   (needs SEC_USER_AGENT, like the nightly run)
"""
import json
import logging
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

from . import config as C
from . import metrics as M
from . import prices as P
from . import score as S
from . import sec_data as SD
from .facts import Facts
from .sectors import load_overrides, model_for, resolve_sector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "output", "backtest")
WORK = os.environ.get("WORK_DIR", "/tmp/screener")
log = logging.getLogger("screener")

PANEL_COLS = (["date", "ticker", "cik", "sector", "sic", "market_cap", "avg_dollar_volume", "price",
               "revenue_ttm", "fcf_ttm", "sbc_ttm", "net_income_ttm", "exclusion_reason"]
              + list(C.PARAMS))


def month_ends(start, end):
    return [d.date() for d in pd.date_range(start, end, freq="ME")]


# ---------- prices as they looked on a past date ----------
def split_factor_after(splits: pd.Series, d: date) -> float:
    """Product of split ratios that happened after d (1.0 if none)."""
    if splits is None or splits.empty:
        return 1.0
    s = splits[(splits.index.date > d) & (splits > 0)]
    return float(np.prod(s.values)) if len(s) else 1.0


def split_factor_between(splits: pd.Series, a: date, b: date) -> float:
    """Product of split ratios in (a, b]: shares reported on day a, priced on day b."""
    if splits is None or splits.empty or a is None:
        return 1.0
    s = splits[(splits.index.date > a) & (splits.index.date <= b) & (splits > 0)]
    return float(np.prod(s.values)) if len(s) else 1.0


def frame_as_of(df: pd.DataFrame, d: date, splits: pd.Series):
    """Close/Volume as yfinance would have shown them on day d.

    yfinance adjusts history for every split up to today. On day d the price was
    higher by the splits that came later, and volume lower. Close is the
    dividend-adjusted series, scaled so that its value on d is the traded price.
    """
    sub = df[df.index.date <= d]
    if len(sub) < 30 or (d - sub.index[-1].date()).days > 10:
        return None
    k = split_factor_after(splits, d)
    raw = float(sub["Close"].iloc[-1]) * k
    adj_last = float(sub["Adj Close"].iloc[-1])
    if not adj_last > 0:
        return None
    return pd.DataFrame({"Close": sub["Adj Close"] * (raw / adj_last), "Volume": sub["Volume"] / k})


def download_history(tickers, start, chunk=100):
    """{ticker: DataFrame[Close, Adj Close, Volume]}, {ticker: splits Series}."""
    import yfinance as yf
    frames, splits = {}, {}
    tickers = list(dict.fromkeys(tickers))
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        df = None
        for attempt in range(3):
            try:
                df = yf.download(part, start=start, interval="1d", auto_adjust=False, actions=True,
                                 group_by="ticker", threads=True, progress=False)
                break
            except Exception as e:
                log.warning("history chunk %s failed (%s), retry %s", i, e, attempt + 1)
                time.sleep(5 * (attempt + 1))
        if df is None or df.empty:
            continue
        for t in part:
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
                px = sub[["Close", "Adj Close", "Volume"]].dropna()
                if len(px) > 30:
                    frames[t] = px
                    sp = sub["Stock Splits"] if "Stock Splits" in sub else pd.Series(dtype=float)
                    splits[t] = sp[sp.fillna(0) > 0]
            except Exception:
                continue
        time.sleep(1.0)
    log.info("history: %s of %s tickers", len(frames), len(tickers))
    return frames, splits


# ---------- one company, all dates ----------
_FACTS = _SUBS = None


def _init_worker(facts_path, subs_path):
    global _FACTS, _SUBS
    _FACTS, _SUBS = SD.Zip(facts_path), SD.Zip(subs_path)


def company_rows(job):
    """Model rows for one company on every date it was in the size/liquidity universe."""
    base, dates, px_df, splits = job
    cf = _FACTS.get(base["cik"])
    sub = _SUBS.get(base["cik"])
    rows = []
    for d in dates:
        try:
            F = M.Fund(Facts(cf, as_of=d))
        except Exception:
            continue
        if len(F.fy_ends) < C.MIN_ANNUAL_REPORTS or not F.bs_date or not F.shares:
            continue
        if (d - F.bs_date).days > C.BACKTEST_STALE_DAYS or (F.rev_ttm or 0) < C.PREFILTER_MIN_REVENUE:
            continue
        fr = frame_as_of(px_df, d, splits) if px_df is not None else None
        if fr is None:
            continue
        # a split after the filing's share count date: restate the count to the price's basis
        F.shares *= split_factor_between(splits, F.shares_date, d)
        try:
            px = P.price_info(fr)
            m = M.regular(F, px)
        except Exception:
            continue
        if (m.get("market_cap") or 0) < C.MIN_MARKET_CAP or (m.get("avg_dollar_volume") or 0) < C.MIN_DOLLAR_VOLUME:
            continue        # outside the universe on that date: not stored
        m.update(base)
        m["date"] = d.isoformat()
        m["price"] = px["price"]
        m["filing_flags"] = SD.submission_summary(sub, d).get("filing_flags", []) if sub else []
        m["exclusion_reason"] = S.gate_regular(m)
        if not m["exclusion_reason"] and m.get("revenue_ttm") and m["market_cap"] / m["revenue_ttm"] > C.BACKTEST_MAX_MCAP_TO_REVENUE:
            m["exclusion_reason"] = "share_count_suspect_check_manually"   # share count far too high
        rows.append({c: m.get(c) for c in PANEL_COLS})
    return rows


def survivor_rows(job):
    """Large filers that are not on today's ticker list: they existed but we have no prices."""
    cik, dates = job
    cf = _FACTS.get(cik)
    if not cf or "us-gaap" not in cf.get("facts", {}):
        return []
    try:
        full = M.Fund(Facts(cf))
    except Exception:
        return []
    if max(full.a_rev.values(), default=0) < C.BACKTEST_SURVIVOR_MIN_REVENUE:
        return []
    out = []
    for d in dates:
        try:
            F = M.Fund(Facts(cf, as_of=d))
        except Exception:
            continue
        if F.bs_date and (d - F.bs_date).days <= C.BACKTEST_STALE_DAYS \
                and (F.rev_ttm or 0) >= C.BACKTEST_SURVIVOR_MIN_REVENUE:
            out.append({"date": d.isoformat(), "cik": cik, "revenue_ttm": F.rev_ttm})
    return out


def score_panel(panel: pd.DataFrame, params=None, weights=None) -> pd.DataFrame:
    """Sector-relative scores for the companies that passed the gates, date by date."""
    params, weights = params or C.PARAMS, weights or C.WEIGHTS
    out = []
    for d, g in panel[panel["exclusion_reason"].isna()].groupby("date"):
        sc = S.score(g, params, weights, "sector")
        if sc.empty:
            continue
        sc = sc.reset_index(drop=True)
        sc["rank"] = sc.index + 1
        out.append(sc)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    end = os.environ.get("BACKTEST_END") or date.today().isoformat()
    dates = month_ends(os.environ.get("BACKTEST_FROM") or C.BACKTEST_START, end)
    log.info("backtest: %s month-ends %s .. %s", len(dates), dates[0], dates[-1])

    tick = SD.tickers()
    facts_path = SD.download(C.SEC_FACTS_ZIP_URL, os.path.join(WORK, "companyfacts.zip"))
    subs_path = SD.download(C.SEC_SUBMISSIONS_ZIP_URL, os.path.join(WORK, "submissions.zip"))
    facts, subs = SD.Zip(facts_path), SD.Zip(subs_path)

    # companies that ever looked like the regular model's universe
    overrides = load_overrides(os.path.join(ROOT, C.SECTOR_OVERRIDES_FILE))
    cache = P.load_sector_cache(os.path.join(ROOT, C.SECTOR_CACHE_FILE)).set_index("ticker")
    bases = []
    for row in tick:
        ss = SD.submission_summary(subs.get(row["cik"]), date.today())
        sic = ss.get("sic")
        if model_for(sic) != "regular":
            continue
        cf = facts.get(row["cik"])
        if not cf or "us-gaap" not in cf.get("facts", {}):
            continue
        try:
            full = M.Fund(Facts(cf))
        except Exception:
            continue
        if len(full.fy_ends) < C.MIN_ANNUAL_REPORTS or max(full.a_rev.values(), default=0) < C.PREFILTER_MIN_REVENUE:
            continue
        yf_sec = cache["yf_sector"].get(row["ticker"]) if row["ticker"] in cache.index else None
        sector, _ = resolve_sector(row["ticker"], sic, yf_sec or None, overrides, C.YF_SECTOR_MAP)
        bases.append({"ticker": row["ticker"], "cik": row["cik"], "sic": sic, "sector": sector, "model": "regular"})
    limit = int(os.environ.get("BACKTEST_LIMIT") or 0)     # small trial runs
    if limit:
        bases = sorted(bases, key=lambda b: b["ticker"])[:: max(1, len(bases) // limit)][:limit]
    log.info("candidates: %s companies", len(bases))

    frames, splits = download_history([b["ticker"] for b in bases] + C.BACKTEST_BENCHMARKS,
                                      C.BACKTEST_PRICE_START)

    jobs = [(b, dates, frames.get(b["ticker"]), splits.get(b["ticker"])) for b in bases if b["ticker"] in frames]
    rows = []
    workers = max(1, (os.cpu_count() or 2))
    with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(facts_path, subs_path)) as ex:
        for i, r in enumerate(ex.map(company_rows, jobs, chunksize=8)):
            rows.extend(r)
            if i % 250 == 0:
                log.info("companies done: %s/%s, rows %s, %.0f min", i, len(jobs), len(rows), (time.time() - t0) / 60)
    panel = pd.DataFrame(rows, columns=PANEL_COLS)
    log.info("panel rows: %s", len(panel))

    # survivorship: big filers no longer on the ticker list (quarter-ends only, to save time)
    listed = {int(r["cik"]) for r in tick}
    other = [int(n[3:13]) for n in facts.names if n.startswith("CIK") and int(n[3:13]) not in listed]
    if limit:
        other = other[:limit * 5]
    q_dates = [d for d in dates if d.month in (3, 6, 9, 12)]
    surv = []
    with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(facts_path, subs_path)) as ex:
        for r in ex.map(survivor_rows, [(c, q_dates) for c in other], chunksize=32):
            surv.extend(r)
    surv = pd.DataFrame(surv, columns=["date", "cik", "revenue_ttm"])

    sc = score_panel(panel)
    keep = ["date", "ticker", "score", "rank", "peer_group"] + [f"{f}_score" for f in C.WEIGHTS]
    panel = panel.merge(sc[keep] if len(sc) else pd.DataFrame(columns=keep), on=["date", "ticker"], how="left")
    panel.to_csv(os.path.join(OUT, "panel.csv.gz"), index=False, float_format="%.5g")

    me = pd.DataFrame({t: f["Adj Close"] for t, f in frames.items()})
    me = me[me.index >= pd.Timestamp(C.BACKTEST_START) - pd.Timedelta(days=40)]
    monthly = me.resample("ME").last()
    last_seen = me.apply(lambda s: s.last_valid_index())
    monthly.to_csv(os.path.join(OUT, "prices_monthly.csv.gz"), float_format="%.5g")
    last_seen.rename("last_price_date").to_csv(os.path.join(OUT, "last_price_date.csv"))
    surv.groupby("date").size().rename("missing_large_filers").to_csv(os.path.join(OUT, "survivorship.csv"))

    summary = {"limit": limit, "run_utc": pd.Timestamp.now("UTC").isoformat(timespec="seconds"), "dates": len(dates),
               "first": dates[0].isoformat(), "last": dates[-1].isoformat(), "candidates": len(bases),
               "with_prices": len(jobs), "panel_rows": int(len(panel)),
               "passed_gates_rows": int(panel["exclusion_reason"].isna().sum()),
               "minutes": round((time.time() - t0) / 60, 1)}
    with open(os.path.join(OUT, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=2)
    log.info("backtest done: %s", summary)


if __name__ == "__main__":
    main()
