"""Sector classification: override -> yfinance -> SIC. Offline."""
from datetime import date

import pandas as pd

from screener import config as C
from screener import prices as P
from screener.sectors import load_overrides, map_yf_sector, resolve_sector, sector_for


def test_yf_names_map_to_model_sectors():
    assert map_yf_sector("Healthcare", C.YF_SECTOR_MAP) == "Health Care"
    assert map_yf_sector("Consumer Cyclical", C.YF_SECTOR_MAP) == "Consumer Discretionary"
    assert map_yf_sector("Financial Services", C.YF_SECTOR_MAP) == "Financials"
    assert map_yf_sector("Something New", C.YF_SECTOR_MAP) is None
    assert map_yf_sector(None, C.YF_SECTOR_MAP) is None
    # every mapped sector is one the SIC classifier also uses
    sic_sectors = {sector_for(s) for s in range(100, 10000)}
    assert set(C.YF_SECTOR_MAP.values()) <= sic_sectors


def test_priority_override_then_yfinance_then_sic():
    ov = {"SNA": "Industrials"}
    # Visa: SIC 7389 (business services) -> Industrials; yfinance says Financial Services
    assert sector_for(7389) == "Industrials"
    assert resolve_sector("V", 7389, "Financial Services", ov, C.YF_SECTOR_MAP) == ("Financials", "yfinance")
    # override wins over yfinance
    assert resolve_sector("sna", 3420, "Basic Materials", ov, C.YF_SECTOR_MAP) == ("Industrials", "override")
    # no / unknown yfinance sector -> SIC
    assert resolve_sector("X", 1311, None, ov, C.YF_SECTOR_MAP) == ("Energy", "sic")
    assert resolve_sector("X", 1311, "Weird", ov, C.YF_SECTOR_MAP) == ("Energy", "sic")


def test_load_overrides(tmp_path):
    p = tmp_path / "ov.csv"
    p.write_text("ticker,sector,reason\ncrox,Consumer Discretionary,footwear\n,Energy,blank\n")
    assert load_overrides(str(p)) == {"CROX": "Consumer Discretionary"}
    assert load_overrides(str(tmp_path / "missing.csv")) == {}
    # the real override file parses and only uses known sectors
    import os
    real = load_overrides(os.path.join(os.path.dirname(os.path.dirname(__file__)), C.SECTOR_OVERRIDES_FILE))
    assert set(real.values()) <= set(C.YF_SECTOR_MAP.values())


def test_sector_cache_refresh_and_failures(tmp_path):
    cache = tmp_path / "c.csv"
    pd.DataFrame([
        {"ticker": "OLD", "yf_sector": "Energy", "yf_industry": "x", "fetched": "2026-01-01"},
        {"ticker": "NEW", "yf_sector": "Utilities", "yf_industry": "y", "fetched": "2026-12-10"},
        {"ticker": "KEEP", "yf_sector": "Technology", "yf_industry": "z", "fetched": "2026-01-01"},
    ]).to_csv(cache, index=False)
    calls = []

    def fake(t):
        calls.append(t)
        if t == "KEEP":
            raise ConnectionError("down")
        return {"OLD": ("Industrials", "Tools"), "ADD": (None, None)}[t]

    out = P.sector_profiles(["OLD", "NEW", "KEEP", "ADD"], str(cache), 30, 7,
                            workers=2, today=date(2026, 12, 15), fetch=fake)
    # NEW is fresh, not refetched; failures (KEEP error, ADD empty) get one retry
    assert sorted(calls) == ["ADD", "ADD", "KEEP", "KEEP", "OLD"]
    assert out["OLD"] == ("Industrials", "Tools")
    assert out["NEW"] == ("Utilities", "y")
    assert out["KEEP"] == ("Technology", "z")               # network error keeps the old value
    assert out["ADD"] == (None, None)
    again = pd.read_csv(cache, dtype=str, keep_default_na=False)
    assert set(again["ticker"]) == {"OLD", "NEW", "KEEP", "ADD"}


def test_retry_recovers_flaky_fetch(tmp_path):
    seen = set()

    def flaky(t):
        if t not in seen:
            seen.add(t)
            raise ConnectionError("Invalid Crumb")
        return "Technology", "Software"

    out = P.sector_profiles(["A", "B"], str(tmp_path / "c.csv"), 30, 7, workers=2,
                            today=date(2026, 12, 15), fetch=flaky)
    assert out == {"A": ("Technology", "Software"), "B": ("Technology", "Software")}


def test_small_sector_pooled_and_marked():
    from screener import score as S
    import numpy as np
    rng = np.random.default_rng(0)
    n = 30
    df = pd.DataFrame({p: rng.normal(size=n) for p in C.PARAMS})
    df["ticker"] = [f"T{i}" for i in range(n)]
    df["sector"] = ["Technology"] * 25 + ["Financials"] * 5
    sc = S.score(df, C.PARAMS, C.WEIGHTS, "sector")
    assert (sc.loc[sc.sector == "Technology", "peer_group"] == "Technology").all()
    assert (sc.loc[sc.sector == "Financials", "peer_group"] == "all (sector too small)").all()
