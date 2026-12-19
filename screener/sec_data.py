"""Download SEC bulk files and read single companies out of them."""
import json
import logging
import os
import time
import zipfile
from datetime import date, timedelta

import requests

from . import config

log = logging.getLogger("screener")
if not config.SEC_USER_AGENT:
    raise SystemExit("SEC_USER_AGENT is not set: add it as a GitHub repository secret "
                     "(Settings -> Secrets and variables -> Actions), e.g. 'Name Surname you@example.com'")
HEADERS = {"User-Agent": config.SEC_USER_AGENT, "Accept-Encoding": "gzip, deflate"}


def download(url, path, tries=4):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    for a in range(tries):
        try:
            with requests.get(url, headers=HEADERS, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(path, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
            log.info("downloaded %s (%.0f MB)", url, os.path.getsize(path) / 1e6)
            return path
        except Exception as e:
            log.warning("download %s failed (%s), retry %s", url, e, a + 1)
            time.sleep(15 * (a + 1))
    raise RuntimeError(f"could not download {url}")


def tickers():
    ua = config.SEC_USER_AGENT
    log.info("SEC contact check: length=%s has_at=%s ascii=%s words=%s",
             len(ua), "@" in ua, ua.isascii(), len(ua.split()))
    for a in range(4):
        r = requests.get(config.SEC_TICKERS_URL, headers=HEADERS, timeout=60)
        if r.status_code == 200:
            break
        log.warning("SEC answered %s: %s", r.status_code, r.text[:300].replace("\n", " "))
        time.sleep(30 * (a + 1))
    r.raise_for_status()
    j = r.json()
    fields = j["fields"]
    rows = [dict(zip(fields, row)) for row in j["data"]]
    seen, out = set(), []
    for row in rows:
        if row.get("exchange") not in config.EXCHANGES:
            continue
        if row["cik"] in seen:
            continue
        seen.add(row["cik"])
        out.append(row)
    log.info("tickers on main exchanges: %s companies", len(out))
    return out


class Zip:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        self.names = set(self.z.namelist())

    def get(self, cik):
        name = f"CIK{int(cik):010d}.json"
        if name not in self.names:
            return None
        with self.z.open(name) as fh:
            return json.load(fh)


def submission_summary(sub: dict, today: date):
    """SIC code, recent risk filings, last report date."""
    if not sub:
        return {}
    out = {"sic": int(sub["sic"]) if str(sub.get("sic", "")).isdigit() else None,
           "sic_description": sub.get("sicDescription"),
           "state": sub.get("stateOfIncorporation")}
    rec = sub.get("filings", {}).get("recent", {})
    forms = rec.get("form", [])
    dates = rec.get("filingDate", [])
    items = rec.get("items", [""] * len(forms))
    cutoff = (today - timedelta(days=365)).isoformat()
    flags = []
    last_report = None
    asof = today.isoformat()
    for f, d, it in zip(forms, dates, items):
        if d > asof:            # point-in-time (backtests): ignore filings after `today`
            continue
        if f in ("10-K", "10-Q") and last_report is None:
            last_report = d
        if d < cutoff:
            continue
        if f in ("NT 10-K", "NT 10-Q"):
            flags.append(f"late_filing_{f.split()[1]}_{d}")
        if f.startswith("8-K") and it:
            parts = {p.strip() for p in str(it).split(",")}
            if "4.01" in parts:
                flags.append(f"auditor_change_{d}")
            if "4.02" in parts:
                flags.append(f"restatement_non_reliance_{d}")
    out["filing_flags"] = sorted(set(flags))
    out["last_report_date"] = last_report
    return out
