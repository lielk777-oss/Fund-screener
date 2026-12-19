"""Pull clean numbers out of one company's SEC 'companyfacts' JSON.

Three kinds of reads:
  ttm(tags)      - trailing twelve months for flow items (revenue, cash flow ...)
  latest(tags)   - most recent balance-sheet value
  annual(tags)   - fiscal-year series {fy_end_date: value}, oldest -> newest
Companies switch XBRL tags over the years, so each read takes a priority list of
tags and merges them period by period (earlier tag in the list wins).
"""
from datetime import date, timedelta

GOOD_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-KT/A",
              "20-F", "20-F/A", "40-F", "40-F/A"}  # foreign filers that report in US GAAP


def _d(s):
    return date.fromisoformat(s)


class Facts:
    def __init__(self, cf: dict, as_of: date | None = None):
        """as_of: see only facts filed on or before this date (point-in-time, for backtests)."""
        self.cf = cf or {}
        self.as_of = as_of.isoformat() if as_of else None
        self.gaap = self.cf.get("facts", {}).get("us-gaap", {})
        self.dei = self.cf.get("facts", {}).get("dei", {})
        self._cache = {}

    # ---------- raw entries ----------
    def _entries(self, tag, unit="USD", taxonomy="us-gaap"):
        src = self.gaap if taxonomy == "us-gaap" else self.dei
        node = src.get(tag)
        if not node:
            return []
        rows = node.get("units", {}).get(unit, [])
        if self.as_of:
            rows = [r for r in rows if r.get("filed", "9999") <= self.as_of]
        return [r for r in rows if r.get("form") in GOOD_FORMS or taxonomy == "dei"]

    def _merged(self, tags, unit="USD", duration=True):
        """{(start,end) or end: (val, filed)} merged over tags by priority."""
        key = (tuple(tags), unit, duration)
        if key in self._cache:
            return self._cache[key]
        out = {}
        for tag in tags:
            per_tag = {}
            for r in self._entries(tag, unit):
                has_start = "start" in r
                if duration != has_start:
                    continue
                k = (_d(r["start"]), _d(r["end"])) if duration else _d(r["end"])
                prev = per_tag.get(k)
                if prev is None or r.get("filed", "") > prev[1]:
                    per_tag[k] = (float(r["val"]), r.get("filed", ""))
            for k, v in per_tag.items():
                out.setdefault(k, v)          # higher-priority tag already there wins
        self._cache[key] = out
        return out

    # ---------- flows ----------
    def annual(self, tags, unit="USD"):
        m = self._merged(tags, unit, duration=True)
        rows = {}
        for (s, e), (v, _) in m.items():
            if 350 <= (e - s).days <= 380:
                rows[e] = v
        return _dedupe_close_dates(rows)

    def ttm(self, tags, unit="USD"):
        """Trailing 12 months: FY + current YTD - prior-year YTD."""
        m = self._merged(tags, unit, duration=True)
        if not m:
            return None, None
        periods = [(s, e, v) for (s, e), (v, _) in m.items() if 80 <= (e - s).days <= 380]
        if not periods:
            return None, None
        latest_end = max(e for _, e, _ in periods)
        at_end = [(s, e, v) for s, e, v in periods if e == latest_end]
        annual_at_end = [p for p in at_end if (p[1] - p[0]).days >= 350]
        if annual_at_end:
            return annual_at_end[0][2], latest_end
        ytd = max(at_end, key=lambda p: (p[1] - p[0]).days)
        ys, ye, yv = ytd
        ylen = (ye - ys).days
        fy = [p for p in periods if (p[1] - p[0]).days >= 350
              and abs((p[1] - (ys - timedelta(days=1))).days) <= 10]
        prior = [p for p in periods if abs((p[1] - p[0]).days - ylen) <= 10
                 and abs((p[1] - (ye - timedelta(days=365))).days) <= 15]
        if fy and prior:
            return fy[0][2] + yv - prior[0][2], latest_end
        # fallback: latest annual if recent enough
        ann = self.annual(tags, unit)
        if ann:
            last_end = max(ann)
            if (latest_end - last_end).days <= 200:
                return ann[last_end], last_end
        return None, None

    # ---------- balances ----------
    def instants(self, tags, unit="USD"):
        m = self._merged(tags, unit, duration=False)
        return {e: v for e, (v, _) in m.items()}

    def latest(self, tags, unit="USD"):
        inst = self.instants(tags, unit)
        if not inst:
            return None, None
        e = max(inst)
        return inst[e], e

    def at(self, tags, target: date, tol_days=45, unit="USD"):
        inst = self.instants(tags, unit)
        best = None
        for e, v in inst.items():
            dd = abs((e - target).days)
            if dd <= tol_days and (best is None or dd < best[0]):
                best = (dd, v)
        return None if best is None else best[1]

    # ---------- shares ----------
    def shares_outstanding(self):
        """Latest total shares (sums share classes reported for the same date)."""
        rows = self._entries("EntityCommonStockSharesOutstanding", unit="shares", taxonomy="dei")
        if rows:
            # group by (end, accn): share classes reported in one filing are summed
            by_key = {}
            for r in rows:
                by_key.setdefault((r["end"], r.get("accn", "")), []).append(float(r["val"]))
            last = max(by_key, key=lambda k: k[0])
            return sum(by_key[last]), _d(last[0])
        v, e = self.latest(["CommonStockSharesOutstanding"], unit="shares")
        if v:
            return v, e
        v, e = self.ttm(["WeightedAverageNumberOfDilutedSharesOutstanding"], unit="shares")
        return v, e

    def shares_annual(self):
        a = self.annual(["WeightedAverageNumberOfDilutedSharesOutstanding",
                         "WeightedAverageNumberOfSharesOutstandingBasic"], unit="shares")
        return a


def _dedupe_close_dates(rows: dict):
    """Keep one value per fiscal year (ends within 20 days collapse)."""
    out = {}
    for e in sorted(rows):
        if out and (e - max(out)).days < 20:
            out[max(out)] = rows[e]
            continue
        out[e] = rows[e]
    return dict(sorted(out.items()))


def last_n(series: dict, n: int):
    keys = sorted(series)[-n:]
    return [series[k] for k in keys], keys
