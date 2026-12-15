"""Daily prices via yfinance, and the price-based parameters."""
import bisect
import logging
import time
from datetime import date

import numpy as np
import pandas as pd

log = logging.getLogger("screener")


def download(tickers, period="6y", chunk=100, pause=1.0):
    """Return {ticker: DataFrame[Close, Volume]} with adjusted closes."""
    import yfinance as yf
    out = {}
    tickers = list(dict.fromkeys(tickers))
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        for attempt in range(3):
            try:
                df = yf.download(part, period=period, interval="1d", auto_adjust=True,
                                 group_by="ticker", threads=True, progress=False)
                break
            except Exception as e:  # network hiccup
                log.warning("price chunk %s failed (%s), retry %s", i, e, attempt + 1)
                time.sleep(5 * (attempt + 1))
                df = None
        if df is None or df.empty:
            continue
        for t in part:
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
                sub = sub[["Close", "Volume"]].dropna()
                if len(sub) > 30:
                    out[t] = sub
            except Exception:
                continue
        time.sleep(pause)
    log.info("prices: %s of %s tickers", len(out), len(tickers))
    return out


def price_info(df: pd.DataFrame):
    """Price-based parameters from one ticker's history."""
    close = df["Close"].astype(float)
    vol = df["Volume"].astype(float)
    idx = [d.date() for d in close.index]
    vals = close.values
    n = len(vals)
    info = {"price": float(vals[-1]), "last_date": idx[-1].isoformat()}
    tail = min(60, n)
    info["adv"] = float((close.iloc[-tail:] * vol.iloc[-tail:]).mean())
    if n > 252:
        info["ret_12_1"] = float(vals[-22] / vals[-253] - 1)
    hi = float(close.iloc[-252:].max())
    info["pct_52w"] = float(vals[-1] / hi) if hi > 0 else None
    rets = np.diff(np.log(vals[-253:])) if n > 30 else None
    info["vol_1y"] = float(np.std(rets) * np.sqrt(252)) if rets is not None and len(rets) > 20 else None

    def price_on(d: date):
        i = bisect.bisect_right(idx, d) - 1
        if i < 0 or (d - idx[i]).days > 10:
            return None
        return float(vals[i])

    def reaction(d: date, days=3):
        """Return from the close before the filing to `days` trading days after."""
        i = bisect.bisect_left(idx, d)
        if i <= 0 or i + days >= n:
            return None
        return float(vals[i + days - 1] / vals[i - 1] - 1)

    info["price_on"] = price_on
    info["reaction"] = reaction
    return info


# ---- sector / industry from yfinance, with a CSV cache ----
CACHE_COLS = ["ticker", "yf_sector", "yf_industry", "fetched"]


def _fetch_profile(ticker):
    import yfinance as yf
    info = yf.Ticker(ticker).info or {}
    return info.get("sector"), info.get("industry")


def _safe(fn):
    def run(t):
        try:
            return fn(t)
        except Exception:   # network error, unknown ticker, rate limit
            return None
    return run


class _Row:
    def __init__(self, ticker, yf_sector, yf_industry, fetched):
        self.ticker, self.yf_sector, self.yf_industry, self.fetched = ticker, yf_sector, yf_industry, fetched


def load_sector_cache(path):
    import os
    if not os.path.exists(path):
        return pd.DataFrame(columns=CACHE_COLS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return df.reindex(columns=CACHE_COLS, fill_value="")


def sector_profiles(tickers, cache_path, max_age_days, retry_days, workers=4,
                    budget_minutes=40, today=None, fetch=None):
    """Return {ticker: (yf_sector, yf_industry)}; refresh stale cache entries.

    Never raises on network errors: a ticker that can't be fetched keeps its old
    cache entry (if any) or is left out, and the caller falls back to SIC.
    """
    import os
    import zlib
    from concurrent.futures import ThreadPoolExecutor
    today = today or date.today()
    fetch = fetch or _fetch_profile
    cache = load_sector_cache(cache_path)
    rows = {r.ticker: r for r in cache.itertuples(index=False)}

    def stale(t):
        r = rows.get(t)
        if r is None:
            return True
        try:
            age = (today - date.fromisoformat(r.fetched)).days
        except ValueError:
            return True
        # spread refreshes over ~10 days so the whole universe doesn't expire on one night
        limit = max_age_days + zlib.crc32(t.encode()) % 10 if r.yf_sector else retry_days
        return age >= limit

    todo = [t for t in dict.fromkeys(tickers) if stale(t)]
    log.info("sectors: %s tickers, %s to fetch from yfinance", len(set(tickers)), len(todo))
    start = time.time()
    over = lambda: time.time() - start >= budget_minutes * 60
    retry = []

    def store(t, res):
        if res is None or not res[0]:
            retry.append(t)
            return
        rows[t] = _Row(t, res[0], res[1] or "", today.isoformat())

    step = max(1, workers) * 10
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for i in range(0, len(todo), step):
            if over():
                break
            part = todo[i:i + step]
            for t, res in zip(part, ex.map(_safe(fetch), part)):
                store(t, res)
    # parallel requests sometimes get refused by Yahoo ("Invalid Crumb"): one slow retry
    first_failures, retry = retry, []
    for t in first_failures:
        if over():
            retry.append(t)
            continue
        store(t, _safe(fetch)(t))
    for t in retry:
        # still nothing: keep an older good value if there is one, else remember the miss
        old = rows.get(t)
        if old is None or not old.yf_sector:
            rows[t] = _Row(t, "", "", today.isoformat())
    if over():
        log.warning("sectors: fetch budget of %s min used; the rest is fetched next run "
                    "(meanwhile cache or SIC is used)", budget_minutes)
    done, failed = len(todo) - len(retry), len(retry)
    log.info("sectors: fetched %s, without sector %s", done, failed)
    out_df = pd.DataFrame([{c: getattr(r, c) for c in CACHE_COLS} for r in rows.values()], columns=CACHE_COLS)
    out_df = out_df.sort_values("ticker")
    try:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        out_df.to_csv(cache_path, index=False)
    except OSError as e:
        log.warning("sectors: could not write cache (%s)", e)
    return {r.ticker: (r.yf_sector or None, r.yf_industry or None) for r in rows.values()}
