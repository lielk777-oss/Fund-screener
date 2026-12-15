"""SIC code -> sector and model type."""

BANK_SIC = {6021, 6022, 6029, 6035, 6036}
INSURANCE_SIC = {6311, 6321, 6324, 6331, 6351, 6361, 6399}
REIT_SIC = {6798}
EXCLUDE_SIC = {6770}  # blank-check companies (SPACs)


def model_for(sic):
    if sic is None:
        return "regular"
    if sic in EXCLUDE_SIC:
        return "excluded"
    if sic in BANK_SIC:
        return "bank"
    if sic in INSURANCE_SIC:
        return "insurance"
    if sic in REIT_SIC:
        return "reit"
    two = sic // 100
    if two in (61, 62, 67) or (two == 60 and sic not in BANK_SIC):
        return "financial_other"   # brokers, lenders, asset managers: not covered yet
    return "regular"


def sector_for(sic):
    if sic is None:
        return "Other"
    t = sic // 100
    if t == 13 or t == 29:
        return "Energy"
    if t in (10, 12, 14, 26, 30, 32, 33, 34) or (t == 28 and sic // 10 not in (283, 284)):
        return "Materials"
    if sic // 10 == 283 or sic // 10 == 384 or t == 80 or sic // 10 == 805:
        return "Health Care"
    if sic // 10 == 284 or t in (20, 21, 54):
        return "Consumer Staples"
    if sic // 10 in (357, 366, 367, 737) or t == 36 or (t == 38 and sic // 10 != 384):
        return "Technology"
    if t == 48 or t in (78, 79) and sic // 10 in (781, 782, 783, 784):
        return "Communication Services"
    if t == 49:
        return "Utilities"
    if t == 65 or sic == 6798:
        return "Real Estate"
    if 60 <= t <= 67:
        return "Financials"
    if t in (15, 16, 17, 35, 40, 41, 42, 44, 45, 46, 47, 50, 51, 73, 87) or sic // 10 == 372:
        return "Industrials"
    if t in (22, 23, 24, 25, 27, 31, 37, 39, 52, 53, 55, 56, 57, 58, 59, 70, 72, 75, 79, 82):
        return "Consumer Discretionary"
    return "Other"


# ---- sector resolution: override file -> yfinance -> SIC ----

def load_overrides(path):
    """{ticker: sector} from the manual override CSV (ticker,sector,reason)."""
    import csv
    import os
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            t = (row.get("ticker") or "").strip().upper()
            s = (row.get("sector") or "").strip()
            if t and s:
                out[t] = s
    return out


def map_yf_sector(name, mapping):
    """Translate a yfinance sector name to the model's sector name; None if unknown."""
    if not name or not isinstance(name, str):
        return None
    return mapping.get(name.strip())


def resolve_sector(ticker, sic, yf_sector, overrides, mapping):
    """Return (sector, source). source is 'override', 'yfinance' or 'sic'."""
    t = (ticker or "").upper()
    if t in overrides:
        return overrides[t], "override"
    s = map_yf_sector(yf_sector, mapping)
    if s:
        return s, "yfinance"
    return sector_for(sic), "sic"
