"""Model settings: thresholds, weights, tag lists.

Every number here matches the approved parameter document
("מודל הסינון המוסדי – פרמטרים לאישור"). Change values here, not in the code.
"""
import os

SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT", ""   # set as a GitHub repository secret (Settings -> Secrets -> Actions)
)
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_FACTS_ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
SEC_SUBMISSIONS_ZIP_URL = "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip"

EXCHANGES = {"NYSE", "Nasdaq", "NYSE American", "CBOE", "NYSE Arca"}

# ---- universe ----
MIN_MARKET_CAP = 2_000_000_000      # $2B
MIN_DOLLAR_VOLUME = 10_000_000      # $10M average daily
MIN_ANNUAL_REPORTS = 5
PREFILTER_MIN_REVENUE = 100_000_000  # cheap filter before downloading prices

# ---- hard gates (regular companies) ----
GATE_NEG_OCF_YEARS = 3               # negative operating cash flow in >=3 of last 5 years
GATE_MIN_INTEREST_COVERAGE = 1.5
GATE_MAX_NET_DEBT_EBITDA = 4.0
GATE_MAX_DEBT_TO_EQUITY = 2.0
GATE_MIN_ALTMAN_Z = 1.81
GATE_MAX_BENEISH_M = -1.78
# negative equity allowed when it comes from buybacks and the business is strong
NEG_EQUITY_EXCEPTION_MIN_COVERAGE = 8.0

# ---- family weights (regular companies) ----
WEIGHTS = {"quality": 0.35, "value": 0.25, "momentum": 0.15, "resilience": 0.15, "growth": 0.10}

# parameter -> (family, direction) ; direction +1 = higher is better, -1 = lower is better
PARAMS = {
    # quality (6)
    "roic": ("quality", +1),
    "gross_profit_to_assets": ("quality", +1),
    "op_margin_level_stability": ("quality", +1),   # pre-combined score, higher better
    "ocf_to_net_income": ("quality", +1),
    "accruals": ("quality", -1),
    "piotroski_f": ("quality", +1),
    # value (4)
    "ebit_to_ev": ("value", +1),
    "fcf_yield": ("value", +1),
    "shareholder_yield": ("value", +1),
    "ev_ebit_vs_5y": ("value", -1),
    # momentum (2)
    "ret_12_1": ("momentum", +1),
    "pct_of_52w_high": ("momentum", +1),
    # resilience (4)
    "net_debt_to_ebitda": ("resilience", -1),
    "interest_coverage": ("resilience", +1),
    "current_ratio": ("resilience", +1),
    "volatility_1y": ("resilience", -1),
    # growth (5)
    "revenue_cagr_3y": ("growth", +1),
    "fcf_per_share_cagr_3y": ("growth", +1),
    "share_change_1y": ("growth", -1),
    "incremental_roic_3y": ("growth", +1),
    "debt_vs_growth_3y": ("growth", -1),
}

MISSING_PERCENTILE = 40.0
MAX_MISSING_PARAMS = 4
MIN_SECTOR_SIZE = 10

# ---- sector classification (CLAUDE.md, section 7, task 2) ----
# order: manual override file -> yfinance sector -> SEC SIC code
SECTOR_OVERRIDES_FILE = "screener/sector_overrides.csv"
SECTOR_CACHE_FILE = "output/cache/yf_sectors.csv"
SECTOR_CACHE_MAX_AGE_DAYS = 30        # refresh a ticker's yfinance sector after this many days
SECTOR_RETRY_FAILED_DAYS = 7          # retry tickers yfinance had no sector for
SECTOR_FETCH_WORKERS = 2
SECTOR_FETCH_BUDGET_MINUTES = 40      # stop fetching after this; the rest fall back to SIC
# yfinance sector name -> sector name used in this model
YF_SECTOR_MAP = {
    "Technology": "Technology",
    "Communication Services": "Communication Services",
    "Healthcare": "Health Care",
    "Financial Services": "Financials",
    "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples",
    "Industrials": "Industrials",
    "Basic Materials": "Materials",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Real Estate": "Real Estate",
}

# ---- special models ----
BANK_WEIGHTS = {"quality": 0.45, "value": 0.30, "momentum": 0.15, "growth": 0.10}
BANK_PARAMS = {
    "roe": ("quality", +1), "roa": ("quality", +1), "efficiency_ratio": ("quality", -1),
    "nim_proxy": ("quality", +1), "provision_to_loans": ("quality", -1),
    "earnings_yield": ("value", +1), "roe_to_ptbv": ("value", +1),
    "ret_12_1": ("momentum", +1), "pct_of_52w_high": ("momentum", +1),
    "bvps_cagr_3y": ("growth", +1),
}
INS_WEIGHTS = {"quality": 0.45, "value": 0.30, "momentum": 0.15, "growth": 0.10}
INS_PARAMS = {
    "combined_ratio_proxy": ("quality", -1), "roe": ("quality", +1), "investment_yield": ("quality", +1),
    "earnings_yield": ("value", +1), "price_to_book": ("value", -1),
    "ret_12_1": ("momentum", +1), "pct_of_52w_high": ("momentum", +1),
    "bvps_cagr_3y": ("growth", +1),
}
REIT_WEIGHTS = {"quality": 0.35, "value": 0.30, "momentum": 0.15, "resilience": 0.20}
REIT_PARAMS = {
    "ffo_payout": ("quality", -1), "ffo_per_share_cagr_3y": ("quality", +1),
    "ffo_yield": ("value", +1),
    "ret_12_1": ("momentum", +1), "pct_of_52w_high": ("momentum", +1),
    "net_debt_to_ebitda": ("resilience", -1), "interest_coverage": ("resilience", +1),
}

TOP_N = 25
HISTORY_TOP_N = 200

# no theme tables: Liel wants no emphasis on any sector or theme (see CLAUDE.md, section 2)
THEMES = {}

# ---- backtest (CLAUDE.md, section 7, task 7) ----
BACKTEST_START = "2015-01-31"          # first month-end scored
BACKTEST_TEST_START = "2022-01-01"     # results from here on are the held-out "exam" period
BACKTEST_PRICE_START = "2009-01-01"    # prices needed for 5-year history and 12-month momentum
BACKTEST_STALE_DAYS = 200              # skip a company whose latest balance sheet is older than this
BACKTEST_SURVIVOR_MIN_REVENUE = 500_000_000   # delisted filers this big are counted as missing
BACKTEST_BENCHMARKS = ["SPY", "RSP"]   # S&P 500, S&P 500 equal weight
BACKTEST_MAX_MCAP_TO_REVENUE = 200      # above this the reported share count is wrong (seen: STAA 2019)
# chosen before looking at the test period (Liel, 20.12.2026): only these are run on it
BACKTEST_TEST_VARIANTS = ["current model", "growth weight 25%"]

# ---- strategy lab (pre-registered 20.12.2026, before running; see screener/strategies.py) ----
STRAT_UNIVERSE_SIZE = 500          # largest companies by market cap on each rebalance date
STRAT_HOLDINGS = 25
STRAT_BUFFER_RANK = 50             # QM-B keeps a holding while it stays in the top 50
STRAT_REBALANCE_MONTHS = (3, 6, 9, 12)
STRAT_COST_PER_SIDE = 0.002
STRAT_TAX_RATE = 0.25              # Israeli capital gains tax on realized gains
STRAT_QUALITY = {"gross_profit_to_assets": +1, "roic": +1, "accruals": -1}
STRAT_NAMES = ["M", "QM", "QM-B"]

# ---- insider-buying strategy (pre-registered 22.12.2026, last attempt; stop rule agreed with Liel) ----
INSIDER_DATA_URL = "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{q}_form345.zip"
INSIDER_FIRST_QUARTER = "2014q1"
INSIDER_WINDOW_DAYS = 90           # purchases filed in the 90 days before the rebalance date
INSIDER_MIN_BUYERS = 2             # distinct officers/directors buying = "cluster"
INSIDER_MIN_VALUE = 100_000        # combined purchase value, USD
INSIDER_MIN_NAMES = 5              # fewer names: the empty slots are held in SPY
STRAT_INSIDER_NAMES = ["IB", "IB-Q"]   # IB-Q: only stocks in the top half of the current model score
INSIDER_MAX_FILING_VALUE = 1_000_000_000   # data errors (wrong price/shares): a single Form 4 above this is dropped
INSIDER_MAX_VALUE_TO_MCAP = 0.05           # ... or above 5% of the company's market cap
