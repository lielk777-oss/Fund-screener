"""Open-market insider purchases (Form 4, code P) from SEC's quarterly
"Insider Transactions Data Sets". Writes output/backtest/insider_purchases.csv.gz:
one row per Form 4 filing that contains open-market purchases, with the filing
date (when the market could know it), issuer CIK, buyers and dollar value.

python -m screener.insiders   (needs SEC_USER_AGENT; run in GitHub Actions)
"""
import io
import logging
import os
import sys
import zipfile
from datetime import date

import pandas as pd

from . import config as C
from . import sec_data as SD

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "output", "backtest")
WORK = os.environ.get("WORK_DIR", "/tmp/screener")
log = logging.getLogger("screener")


def quarters(first: str, today: date):
    y, q = int(first[:4]), int(first[-1])
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        yield f"{y}q{q}"
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)


def _table(z: zipfile.ZipFile, name: str) -> pd.DataFrame:
    hit = [n for n in z.namelist() if os.path.basename(n).upper().startswith(name)]
    if not hit:
        raise KeyError(f"{name} not in {z.namelist()}")
    with z.open(hit[0]) as fh:
        df = pd.read_csv(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"), sep="\t",
                         dtype=str, quoting=3, on_bad_lines="skip")
    df.columns = [c.strip().upper() for c in df.columns]
    return df


def parse_quarter(path: str) -> pd.DataFrame:
    """Rows: accession, filing_date, issuer_cik, ticker, value, buyers (officer/director CIKs)."""
    z = zipfile.ZipFile(path)
    sub = _table(z, "SUBMISSION")
    own = _table(z, "REPORTINGOWNER")
    tr = _table(z, "NONDERIV_TRANS")
    tr = tr[(tr["TRANS_CODE"] == "P") & (tr["TRANS_ACQUIRED_DISP_CD"] == "A")].copy()
    tr["value"] = pd.to_numeric(tr["TRANS_SHARES"], errors="coerce") * pd.to_numeric(tr["TRANS_PRICEPERSHARE"], errors="coerce")
    val = tr.groupby("ACCESSION_NUMBER")["value"].sum()
    sub = sub[sub["ACCESSION_NUMBER"].isin(val.index) & (sub["DOCUMENT_TYPE"] == "4")]
    rel = own["RPTOWNER_RELATIONSHIP"].fillna("")
    own = own[rel.str.contains("Director|Officer", case=False)]
    buyers = own.groupby("ACCESSION_NUMBER")["RPTOWNERCIK"].apply(lambda s: ";".join(sorted(set(s))))
    out = pd.DataFrame({
        "accession": sub["ACCESSION_NUMBER"],
        "filing_date": pd.to_datetime(sub["FILING_DATE"], format="mixed", dayfirst=True, errors="coerce").dt.date,
        "issuer_cik": pd.to_numeric(sub["ISSUERCIK"], errors="coerce"),
        "ticker": sub.get("ISSUERTRADINGSYMBOL"),
    })
    out["value"] = out["accession"].map(val)
    out["buyers"] = out["accession"].map(buyers)
    return out.dropna(subset=["buyers", "filing_date", "issuer_cik"])


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    frames = []
    for q in quarters(C.INSIDER_FIRST_QUARTER, date.today()):
        path = os.path.join(WORK, f"{q}_form345.zip")
        try:
            SD.download(C.INSIDER_DATA_URL.format(q=q), path, tries=2)
            df = parse_quarter(path)
        except Exception as e:
            log.warning("insider data %s: %s", q, e)
            continue
        log.info("%s: %s purchase filings by officers/directors, $%.0fM", q, len(df), df["value"].sum() / 1e6)
        frames.append(df)
        os.remove(path)
    allp = pd.concat(frames, ignore_index=True).drop_duplicates("accession")
    allp.to_csv(os.path.join(OUT, "insider_purchases.csv.gz"), index=False)
    log.info("insider purchases: %s filings, %s .. %s", len(allp), allp["filing_date"].min(), allp["filing_date"].max())


if __name__ == "__main__":
    main()
