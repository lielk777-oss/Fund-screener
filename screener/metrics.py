"""Compute the model's parameters for one company.

Input: Facts (SEC numbers) + Px (price info). Output: a flat dict of
raw parameter values, gate inputs and red flags. Ranking happens in score.py.
"""
import math
from datetime import timedelta

from .facts import Facts

# ---------------- XBRL tag lists ----------------
T = {
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
            "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices"],
    "gp": ["GrossProfit"],
    "ebit": ["OperatingIncomeLoss"],
    "ni": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "pretax": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestPaidNet"],
    "da": ["DepreciationDepreciationAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "div": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "buyback": ["PaymentsForRepurchaseOfCommonStock"],
    "issue": ["ProceedsFromIssuanceOfCommonStock"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "assets": ["Assets"],
    "ca": ["AssetsCurrent"],
    "cl": ["LiabilitiesCurrent"],
    "liab": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"],
    "sti": ["ShortTermInvestments", "MarketableSecuritiesCurrent",
            "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "ltd_nc": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "ltd_c": ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
    "ltd_total": ["LongTermDebt"],
    "st_borrow": ["ShortTermBorrowings"],
    "cp": ["CommercialPaper"],
    "ar": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"],
    "inv": ["InventoryNet"],
    "gw": ["Goodwill"],
    "intang": ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"],
    "ppe": ["PropertyPlantAndEquipmentNet"],
    "re": ["RetainedEarningsAccumulatedDeficit"],
    # banks
    "nii": ["InterestIncomeExpenseNet", "InterestIncomeExpenseAfterProvisionForLoanLoss"],
    "nonint_inc": ["NoninterestIncome"],
    "nonint_exp": ["NoninterestExpense"],
    "provision": ["ProvisionForLoanLeaseAndOtherLosses", "ProvisionForLoanAndLeaseLosses",
                  "ProvisionForCreditLosses", "ProvisionForLoanLossesExpensed"],
    "loans": ["LoansAndLeasesReceivableNetReportedAmount",
              "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss",
              "LoansAndLeasesReceivableNetOfDeferredIncome"],
    "deposits": ["Deposits"],
    # insurance
    "premiums": ["PremiumsEarnedNet", "PremiumsEarnedNetPropertyAndCasualty"],
    "net_inv_inc": ["NetInvestmentIncome"],
    "investments": ["Investments", "InvestmentsFairValueDisclosure"],
    # REIT
    "re_gain": ["GainsLossesOnSalesOfInvestmentRealEstate",
                "GainLossOnSaleOfPropertiesNetOfApplicableIncomeTaxes",
                "GainLossOnDispositionOfAssets1", "GainLossOnSaleOfPropertyPlantEquipment"],
}


def sdiv(a, b):
    if a is None or b is None or b == 0:
        return None
    try:
        r = a / b
    except Exception:
        return None
    return None if (isinstance(r, float) and (math.isnan(r) or math.isinf(r))) else r


def cagr(new, old, years):
    if new is None or old is None or old <= 0 or new <= 0:
        return None
    return (new / old) ** (1 / years) - 1


class Fund:
    """Fundamental snapshot + annual history for one company."""

    def __init__(self, f: Facts):
        self.f = f
        g = lambda k: f.ttm(T[k])[0]
        self.rev_ttm, self.rev_end = f.ttm(T["rev"])
        self.cogs_ttm = g("cogs")
        self.gp_ttm = g("gp")
        if self.gp_ttm is None and self.rev_ttm is not None and self.cogs_ttm is not None:
            self.gp_ttm = self.rev_ttm - self.cogs_ttm
        self.ebit_ttm = g("ebit")
        self.ni_ttm = g("ni")
        self.pretax_ttm = g("pretax")
        self.tax_ttm = g("tax")
        self.int_ttm = g("interest")
        self.da_ttm = g("da")
        self.ocf_ttm = g("ocf")
        self.capex_ttm = g("capex")
        self.div_ttm = g("div") or 0.0
        self.buyback_ttm = g("buyback") or 0.0
        self.issue_ttm = g("issue") or 0.0
        self.sbc_ttm = g("sbc")

        L = lambda k: f.latest(T[k])
        self.assets, self.bs_date = L("assets")
        self.ca = L("ca")[0]
        self.cl = L("cl")[0]
        self.liab = L("liab")[0]
        self.equity = L("equity")[0]
        self.cash = (L("cash")[0] or 0.0)
        self.sti = (L("sti")[0] or 0.0)
        self.gw = L("gw")[0]
        self.intang = L("intang")[0]
        self.debt = self.debt_at(self.bs_date) if self.bs_date else None
        self.shares, self.shares_date = f.shares_outstanding()

        # annual history
        A = lambda k: f.annual(T[k])
        self.a_rev = A("rev")
        self.a_ebit = A("ebit")
        self.a_ni = A("ni")
        self.a_ocf = A("ocf")
        self.a_capex = A("capex")
        self.a_gp = A("gp")
        self.a_cogs = A("cogs")
        self.a_sga = A("sga")
        self.a_da = A("da")
        self.a_tax = A("tax")
        self.a_pretax = A("pretax")
        self.a_shares = f.shares_annual()
        self.fy_ends = sorted(self.a_rev or self.a_ni)

    # balance value at a fiscal-year end
    def bal(self, key, d):
        return self.f.at(T[key], d)

    def debt_at(self, d):
        if d is None:
            return None
        nc = self.f.at(T["ltd_nc"], d, tol_days=5)
        cur = self.f.at(T["ltd_c"], d, tol_days=5)
        stb = self.f.at(T["st_borrow"], d, tol_days=5)
        cp = self.f.at(T["cp"], d, tol_days=5)
        if nc is None:
            tot = self.f.at(T["ltd_total"], d, tol_days=5)
            if tot is not None:
                return tot + (stb or 0) + (cp or 0)
        return (nc or 0) + (cur or 0) + (stb or 0) + (cp or 0)

    def net_debt_at(self, d):
        debt = self.debt_at(d)
        if debt is None:
            return None
        return debt - (self.bal("cash", d) or 0) - (self.bal("sti", d) or 0)

    def tax_rate(self):
        r = sdiv(self.tax_ttm, self.pretax_ttm)
        if r is None or r < 0:
            return 0.21
        return min(r, 0.35)

    def invested_capital_at(self, d):
        eq = self.bal("equity", d)
        debt = self.debt_at(d)
        assets = self.bal("assets", d)
        if eq is None or assets is None:
            return None
        ic = eq + (debt or 0) - (self.bal("cash", d) or 0) - (self.bal("sti", d) or 0)
        return max(ic, 0.1 * assets)

    def annual_val(self, series, d):
        return series.get(d)


# ---------------- composite scores ----------------
def piotroski(F: Fund):
    if len(F.fy_ends) < 3:
        return None
    t, p, pp = F.fy_ends[-1], F.fy_ends[-2], F.fy_ends[-3]
    ni_t, ni_p = F.a_ni.get(t), F.a_ni.get(p)
    ocf_t = F.a_ocf.get(t)
    ta_t, ta_p, ta_pp = F.bal("assets", t), F.bal("assets", p), F.bal("assets", pp)
    pts, n = 0, 0

    def chk(cond):
        nonlocal pts, n
        if cond is None:
            return
        n += 1
        pts += 1 if cond else 0

    roa_t = sdiv(ni_t, ta_p)
    roa_p = sdiv(ni_p, ta_pp)
    chk(None if roa_t is None else roa_t > 0)
    chk(None if ocf_t is None else ocf_t > 0)
    chk(None if roa_t is None or roa_p is None else roa_t > roa_p)
    chk(None if ocf_t is None or ni_t is None else ocf_t > ni_t)
    lev_t = sdiv(F.debt_at(t), ta_t)
    lev_p = sdiv(F.debt_at(p), ta_p)
    chk(None if lev_t is None or lev_p is None else lev_t <= lev_p)
    cr_t = sdiv(F.bal("ca", t), F.bal("cl", t))
    cr_p = sdiv(F.bal("ca", p), F.bal("cl", p))
    chk(None if cr_t is None or cr_p is None else cr_t > cr_p)
    sh_t, sh_p = F.a_shares.get(t), F.a_shares.get(p)
    chk(None if not sh_t or not sh_p else sh_t <= sh_p * 1.005)
    gm = lambda d: sdiv(F.a_gp.get(d) if F.a_gp.get(d) is not None else
                        (None if F.a_rev.get(d) is None or F.a_cogs.get(d) is None
                         else F.a_rev[d] - F.a_cogs[d]), F.a_rev.get(d))
    gm_t, gm_p = gm(t), gm(p)
    chk(None if gm_t is None or gm_p is None else gm_t > gm_p)
    at_t = sdiv(F.a_rev.get(t), ta_p)
    at_p = sdiv(F.a_rev.get(p), ta_pp)
    chk(None if at_t is None or at_p is None else at_t > at_p)
    if n < 6:
        return None
    return round(pts * 9 / n, 2)


def altman_z(F: Fund, mcap):
    ta, tl = F.assets, F.liab
    if not ta or ta <= 0 or tl is None or tl <= 0 or F.ca is None or F.cl is None:
        return None
    re_ = F.f.latest(T["re"])[0]
    if re_ is None or F.ebit_ttm is None or F.rev_ttm is None or mcap is None:
        return None
    return (1.2 * (F.ca - F.cl) / ta + 1.4 * re_ / ta + 3.3 * F.ebit_ttm / ta
            + 0.6 * mcap / tl + 1.0 * F.rev_ttm / ta)


def beneish_m(F: Fund):
    if len(F.fy_ends) < 2:
        return None, 0
    t, p = F.fy_ends[-1], F.fy_ends[-2]
    s_t, s_p = F.a_rev.get(t), F.a_rev.get(p)
    ta_t, ta_p = F.bal("assets", t), F.bal("assets", p)
    ni_t, ocf_t = F.a_ni.get(t), F.a_ocf.get(t)
    if not all([s_t, s_p, ta_t, ta_p]) or ni_t is None or ocf_t is None:
        return None, 0
    real = 0

    def idx(v):
        nonlocal real
        if v is None or v <= 0 or v > 20:
            return 1.0
        real += 1
        return v

    ar_t, ar_p = F.bal("ar", t), F.bal("ar", p)
    dsri = idx(sdiv(sdiv(ar_t, s_t), sdiv(ar_p, s_p)) if ar_t and ar_p else None)
    gp = lambda d: F.a_gp.get(d) if F.a_gp.get(d) is not None else (
        None if F.a_cogs.get(d) is None else F.a_rev[d] - F.a_cogs[d])
    gm_t, gm_p = sdiv(gp(t), s_t), sdiv(gp(p), s_p)
    gmi = idx(sdiv(gm_p, gm_t) if gm_t and gm_p and gm_t > 0 and gm_p > 0 else None)
    ca_t, ca_p = F.bal("ca", t), F.bal("ca", p)
    ppe_t, ppe_p = F.bal("ppe", t), F.bal("ppe", p)
    aqi = None
    if ca_t is not None and ca_p is not None:
        a1 = 1 - (ca_t + (ppe_t or 0)) / ta_t
        a0 = 1 - (ca_p + (ppe_p or 0)) / ta_p
        aqi = sdiv(a1, a0) if a0 > 0 and a1 > 0 else None
    aqi = idx(aqi)
    sgi = idx(sdiv(s_t, s_p))
    da_t, da_p = F.a_da.get(t), F.a_da.get(p)
    depi = None
    if da_t and da_p and ppe_t and ppe_p:
        depi = sdiv(da_p / (da_p + ppe_p), da_t / (da_t + ppe_t))
    depi = idx(depi)
    sga_t, sga_p = F.a_sga.get(t), F.a_sga.get(p)
    sgai = idx(sdiv(sdiv(sga_t, s_t), sdiv(sga_p, s_p)) if sga_t and sga_p else None)
    tata = (ni_t - ocf_t) / ta_t
    real += 1
    cl_t, cl_p = F.bal("cl", t), F.bal("cl", p)
    lvgi = None
    if cl_t is not None and cl_p is not None:
        l1 = (cl_t + (F.debt_at(t) or 0)) / ta_t
        l0 = (cl_p + (F.debt_at(p) or 0)) / ta_p
        lvgi = sdiv(l1, l0)
    lvgi = idx(lvgi)
    m = (-4.84 + 0.92 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi
         - 0.172 * sgai + 4.679 * tata - 0.327 * lvgi)
    return m, real


# ---------------- regular companies ----------------
def regular(F: Fund, px):
    out = {}
    mcap = px["price"] * F.shares if px and F.shares else None
    out["market_cap"] = mcap
    debt = F.debt or 0.0
    cash = F.cash + F.sti
    ev = None if mcap is None else mcap + debt - cash
    out["ev"] = ev
    ebit, ni, ocf = F.ebit_ttm, F.ni_ttm, F.ocf_ttm
    out.update(revenue_ttm=F.rev_ttm, ebit_ttm=ebit, net_income_ttm=ni, ocf_ttm=ocf,
               debt=debt, cash_and_sti=cash, equity=F.equity, assets=F.assets)

    # --- quality ---
    nopat = None if ebit is None else ebit * (1 - F.tax_rate())
    ic = F.invested_capital_at(F.bs_date) if F.bs_date else None
    out["roic"] = sdiv(nopat, ic)
    out["gross_profit_to_assets"] = sdiv(F.gp_ttm, F.assets)
    margins = [sdiv(F.a_ebit.get(d), F.a_rev.get(d)) for d in F.fy_ends[-5:]]
    margins = [m for m in margins if m is not None]
    if len(margins) >= 3:
        mean = sum(margins) / len(margins)
        std = (sum((m - mean) ** 2 for m in margins) / len(margins)) ** 0.5
        out["op_margin_5y_mean"] = mean
        out["op_margin_5y_std"] = std
        out["op_margin_level_stability"] = mean - std
    out["operating_margin_ttm"] = sdiv(ebit, F.rev_ttm)
    out["ocf_to_net_income"] = sdiv(ocf, ni) if ni and ni > 0 else None
    assets_1y = F.bal("assets", F.bs_date - timedelta(days=365)) if F.bs_date else None
    avg_assets = (F.assets + assets_1y) / 2 if F.assets and assets_1y else F.assets
    out["accruals"] = sdiv(None if ni is None or ocf is None else ni - ocf, avg_assets)
    out["piotroski_f"] = piotroski(F)

    # --- value ---
    out["ebit_to_ev"] = sdiv(ebit, ev) if ev and ev > 0 else None
    fcf = None if ocf is None else ocf - (F.capex_ttm or 0)
    out["fcf_ttm"] = fcf
    out["sbc_ttm"] = F.sbc_ttm          # information only (not scored)
    out["fcf_yield"] = sdiv(fcf, mcap)
    out["shareholder_yield"] = sdiv(F.div_ttm + F.buyback_ttm - F.issue_ttm, mcap)
    out["pe_ttm"] = sdiv(mcap, ni) if ni and ni > 0 else None
    out["ev_to_ebit"] = sdiv(ev, ebit) if ebit and ebit > 0 and ev and ev > 0 else None
    hist = []
    for d in F.fy_ends[-6:-1]:          # the 5 fiscal years before the latest
        e_ = F.a_ebit.get(d)
        sh = F.a_shares.get(d)
        p = px["price_on"](d) if px else None
        if not e_ or e_ <= 0 or not sh or not p:
            continue
        ev_d = p * sh + (F.debt_at(d) or 0) - (F.bal("cash", d) or 0) - (F.bal("sti", d) or 0)
        if ev_d > 0:
            hist.append(ev_d / e_)
    if out["ev_to_ebit"] and len(hist) >= 2:
        out["ev_ebit_vs_5y"] = out["ev_to_ebit"] / (sum(hist) / len(hist))

    # --- momentum ---
    if px:
        out["ret_12_1"] = px.get("ret_12_1")
        out["pct_of_52w_high"] = px.get("pct_52w")
        out["volatility_1y"] = px.get("vol_1y")
        out["avg_dollar_volume"] = px.get("adv")

    # --- resilience ---
    ebitda = None if ebit is None else ebit + (F.da_ttm or 0)
    nd = debt - cash
    if ebitda is not None and ebitda > 0:
        out["net_debt_to_ebitda"] = nd / ebitda
    elif nd > 0:
        out["net_debt_to_ebitda"] = 99.0
    if F.int_ttm and F.int_ttm > 0 and ebit is not None:
        out["interest_coverage"] = ebit / F.int_ttm
    elif F.assets and debt < 0.05 * F.assets:
        out["interest_coverage"] = 100.0
    out["current_ratio"] = sdiv(F.ca, F.cl)
    out["debt_to_equity"] = sdiv(debt, F.equity) if F.equity and F.equity > 0 else None

    # --- growth ---
    if len(F.fy_ends) >= 4:
        t, b = F.fy_ends[-1], F.fy_ends[-4]
        out["revenue_cagr_3y"] = cagr(F.a_rev.get(t), F.a_rev.get(b), 3)
        def fcfps(d):
            o, c, s = F.a_ocf.get(d), F.a_capex.get(d) or 0, F.a_shares.get(d)
            return None if o is None or not s else (o - c) / s
        out["fcf_per_share_cagr_3y"] = cagr(fcfps(t), fcfps(b), 3)
        def nopat_a(d):
            e_ = F.a_ebit.get(d)
            return None if e_ is None else e_ * (1 - F.tax_rate())
        dn = None if nopat_a(t) is None or nopat_a(b) is None else nopat_a(t) - nopat_a(b)
        ic_t, ic_b = F.invested_capital_at(t), F.invested_capital_at(b)
        if dn is not None and ic_t is not None and ic_b is not None:
            dic = ic_t - ic_b
            if dic > 0:
                out["incremental_roic_3y"] = dn / dic
            elif dn > 0:
                out["incremental_roic_3y"] = 1.0   # grew profit without extra capital
        nd_t, nd_b = F.net_debt_at(t), F.net_debt_at(b)
        r_t, r_b = F.a_rev.get(t), F.a_rev.get(b)
        if None not in (nd_t, nd_b, r_t, r_b):
            drev = r_t - r_b
            dnd = nd_t - nd_b
            if drev > 0:
                out["debt_vs_growth_3y"] = dnd / drev
            else:
                out["debt_vs_growth_3y"] = 5.0 if dnd > 0 else 0.0
    if len(F.fy_ends) >= 2:
        s_t, s_p = F.a_shares.get(F.fy_ends[-1]), F.a_shares.get(F.fy_ends[-2])
        out["share_change_1y"] = sdiv(s_t, s_p) - 1 if s_t and s_p else None

    # --- gates & fraud scores ---
    ocf5 = [F.a_ocf[d] for d in F.fy_ends[-5:] if d in F.a_ocf]
    out["neg_ocf_years_5"] = sum(1 for v in ocf5 if v < 0)
    out["annual_reports"] = len(F.fy_ends)
    out["altman_z"] = altman_z(F, mcap)
    out["beneish_m"], out["beneish_components"] = beneish_m(F)
    out["ocf_positive_all_5"] = len(ocf5) >= 5 and all(v > 0 for v in ocf5)

    # --- data red flags ---
    flags = []
    if len(F.fy_ends) >= 2:
        t, p = F.fy_ends[-1], F.fy_ends[-2]
        rg = sdiv(F.a_rev.get(t), F.a_rev.get(p))
        rg = None if rg is None else rg - 1
        for key, label in (("ar", "receivables_outpace_sales"), ("inv", "inventory_outpace_sales")):
            a1, a0 = F.bal(key, t), F.bal(key, p)
            g = sdiv(a1, a0)
            if g is not None and rg is not None:
                g -= 1
                if g > 0.10 and g > 1.5 * max(rg, 0.0):
                    flags.append(label)
        gw1, gw0 = F.bal("gw", t), F.bal("gw", p)
        if gw1 and gw0 and gw1 / gw0 - 1 > 0.25:
            flags.append("goodwill_jump")
        d1, d0 = F.debt_at(t), F.debt_at(p)
        if d1 and d0 and d1 / d0 - 1 > 0.5 and F.assets and d1 > 0.05 * F.assets:
            flags.append("debt_jump")
    if len(F.fy_ends) >= 4:
        streak = 0
        for i in range(-3, 0):
            d1, d0 = F.fy_ends[i], F.fy_ends[i - 1]
            n1, n0 = F.net_debt_at(d1), F.net_debt_at(d0)
            r1, r0 = F.a_rev.get(d1), F.a_rev.get(d0)
            if None in (n1, n0, r1, r0) or n0 <= 0 or r0 <= 0 or n1 <= 0:
                continue
            if n1 / n0 - 1 > r1 / r0 - 1:
                streak += 1
        if streak == 3:
            flags.append("debt_funded_growth")
    out["data_flags"] = flags
    return out


# ---------------- banks / insurers / REITs ----------------
def _common_fin(F: Fund, px):
    out = {}
    mcap = px["price"] * F.shares if px and F.shares else None
    out["market_cap"] = mcap
    out.update(net_income_ttm=F.ni_ttm, equity=F.equity, assets=F.assets, revenue_ttm=F.rev_ttm)
    out["roe"] = sdiv(F.ni_ttm, F.equity) if F.equity and F.equity > 0 else None
    out["earnings_yield"] = sdiv(F.ni_ttm, mcap)
    out["pe_ttm"] = sdiv(mcap, F.ni_ttm) if F.ni_ttm and F.ni_ttm > 0 else None
    out["price_to_book"] = sdiv(mcap, F.equity) if F.equity and F.equity > 0 else None
    if px:
        out["ret_12_1"] = px.get("ret_12_1")
        out["pct_of_52w_high"] = px.get("pct_52w")
        out["volatility_1y"] = px.get("vol_1y")
        out["avg_dollar_volume"] = px.get("adv")
    a_eq = F.f.annual(T["equity"]) or {}
    eq_a = {d: F.bal("equity", d) for d in F.fy_ends}
    if len(F.fy_ends) >= 4:
        t, b = F.fy_ends[-1], F.fy_ends[-4]
        bv = lambda d: sdiv(eq_a.get(d), F.a_shares.get(d))
        out["bvps_cagr_3y"] = cagr(bv(t), bv(b), 3)
    ni5 = [F.a_ni[d] for d in F.fy_ends[-5:] if d in F.a_ni]
    out["loss_years_5"] = sum(1 for v in ni5 if v < 0)
    out["annual_reports"] = len(F.fy_ends)
    out["data_flags"] = []
    del a_eq
    return out


def bank(F: Fund, px):
    out = _common_fin(F, px)
    f = F.f
    nii = f.ttm(T["nii"])[0]
    nonint_inc = f.ttm(T["nonint_inc"])[0] or 0
    nonint_exp = f.ttm(T["nonint_exp"])[0]
    prov = f.ttm(T["provision"])[0]
    loans = f.latest(T["loans"])[0]
    deposits = f.latest(T["deposits"])[0]
    out["roa"] = sdiv(F.ni_ttm, F.assets)
    out["nim_proxy"] = sdiv(nii, F.assets)
    out["efficiency_ratio"] = sdiv(nonint_exp, (nii or 0) + nonint_inc) if nii else None
    out["provision_to_loans"] = sdiv(prov, loans)
    out["loans_to_deposits"] = sdiv(loans, deposits)
    tbv = None if F.equity is None else F.equity - (F.gw or 0) - (F.intang or 0)
    ptbv = sdiv(out["market_cap"], tbv) if tbv and tbv > 0 else None
    out["price_to_tangible_book"] = ptbv
    out["roe_to_ptbv"] = sdiv(out["roe"], ptbv)
    return out


def insurer(F: Fund, px):
    out = _common_fin(F, px)
    f = F.f
    prem = f.ttm(T["premiums"])[0]
    nii = f.ttm(T["net_inv_inc"])[0]
    inv = f.latest(T["investments"])[0]
    if F.rev_ttm is not None and F.pretax_ttm is not None and prem:
        out["combined_ratio_proxy"] = (F.rev_ttm - F.pretax_ttm - (nii or 0)) / prem
    out["investment_yield"] = sdiv(nii, inv)
    return out


def reit(F: Fund, px):
    out = _common_fin(F, px)
    f = F.f
    gain = f.ttm(T["re_gain"])[0] or 0
    ni = F.ni_ttm
    ffo = None if ni is None else ni + (F.da_ttm or 0) - gain
    out["ffo_ttm"] = ffo
    out["ffo_yield"] = sdiv(ffo, out["market_cap"])
    out["ffo_payout"] = sdiv(F.div_ttm, ffo) if ffo and ffo > 0 else None
    if len(F.fy_ends) >= 4:
        t, b = F.fy_ends[-1], F.fy_ends[-4]
        def ffops(d):
            n, da, s = F.a_ni.get(d), F.a_da.get(d) or 0, F.a_shares.get(d)
            return None if n is None or not s else (n + da) / s
        out["ffo_per_share_cagr_3y"] = cagr(ffops(t), ffops(b), 3)
    ebit = F.ebit_ttm
    debt = F.debt or 0
    ebitda = None if ebit is None else ebit + (F.da_ttm or 0)
    nd = debt - F.cash - F.sti
    if ebitda and ebitda > 0:
        out["net_debt_to_ebitda"] = nd / ebitda
    if F.int_ttm and F.int_ttm > 0 and ebit is not None:
        out["interest_coverage"] = ebit / F.int_ttm
    return out
