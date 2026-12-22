"""Form 4 parsing for the insider-buying strategy. Offline."""
import zipfile
from datetime import date

from screener import config as C
C.SEC_USER_AGENT = C.SEC_USER_AGENT or "test test@example.com"
from screener import insiders as I  # noqa: E402


def test_parse_quarter_keeps_open_market_buys_by_officers_and_directors(tmp_path):
    p = tmp_path / "q.zip"
    sub = ("ACCESSION_NUMBER\tFILING_DATE\tDOCUMENT_TYPE\tISSUERCIK\tISSUERTRADINGSYMBOL\n"
           "a1\t15-MAR-2016\t4\t111\tAAA\n"        # director buys: kept
           "a2\t16-MAR-2016\t4\t111\tAAA\n"        # 10% owner only: dropped
           "a3\t17-MAR-2016\t4\t222\tBBB\n"        # sale: dropped
           "a4\t18-MAR-2016\t4/A\t111\tAAA\n")     # amendment: dropped
    own = ("ACCESSION_NUMBER\tRPTOWNERCIK\tRPTOWNER_RELATIONSHIP\n"
           "a1\t9001\tDirector\na2\t9002\tTenPercentOwner\na3\t9003\tOfficer\na4\t9001\tDirector\n")
    tr = ("ACCESSION_NUMBER\tTRANS_CODE\tTRANS_ACQUIRED_DISP_CD\tTRANS_SHARES\tTRANS_PRICEPERSHARE\n"
          "a1\tP\tA\t1000\t50\na1\tP\tA\t1000\t52\na2\tP\tA\t5000\t50\na3\tS\tD\t1000\t40\na4\tP\tA\t1\t1\n")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("SUBMISSION.tsv", sub)
        z.writestr("REPORTINGOWNER.tsv", own)
        z.writestr("NONDERIV_TRANS.tsv", tr)
    df = I.parse_quarter(str(p))
    assert list(df["accession"]) == ["a1"]
    r = df.iloc[0]
    assert r["value"] == 102000 and r["buyers"] == "9001" and r["filing_date"] == date(2016, 3, 15)


def test_quarters():
    assert list(I.quarters("2025q3", date(2026, 2, 1))) == ["2025q3", "2025q4", "2026q1"]


def test_insider_picks_cluster_and_spy_fill():
    import pandas as pd
    from screener import strategies as St
    d = pd.Timestamp("2016-03-31")
    u = pd.DataFrame({"date": [d] * 3, "ticker": ["AAA", "BBB", "CCC"], "cik": [111, 222, 333],
                      "market_cap": [3e9, 3e9, 3e9], "score_pct": [0.9, 0.2, 0.9]})
    pur = pd.DataFrame({"filing_date": ["2016-03-01", "2016-03-02", "2016-03-05", "2015-10-01", "2016-03-03", "2016-04-02"],
                        "issuer_cik": [111, 111, 222, 333, 222, 333],
                        "value": [60000, 60000, 500000, 900000, 50000, 900000],
                        "buyers": ["1", "2", "3", "4;5", "6", "7;8"]})
    p = St.insider_picks(u, pur, "IB")[d]
    assert set(p) == {"AAA", "BBB", "SPY"}           # CCC: purchase too old / after the date
    assert abs(p["SPY"] - 3 / 5) < 1e-9
    q = St.insider_picks(u, pur, "IB-Q")[d]
    assert set(q) == {"AAA", "SPY"}                  # BBB is in the bottom half of the model score
