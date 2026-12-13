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
