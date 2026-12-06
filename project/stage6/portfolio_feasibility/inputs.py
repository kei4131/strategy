"""Fixed research inputs and source-aware tool mappings."""
from dataclasses import dataclass
from pathlib import Path
import csv
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "project/stage6/capital_feasibility"))
from run import CAPITALS, PRODUCTS, SOURCE, economic_threshold, etf_order, fund_cycle, get_prices

ASSETS = ("growth", "dividend", "bond_mid_gov", "bond_short_policy", "gold", "us500")
TARGETS = {
    "T1": (1, 0, 0, 0, 0, 0),
    "T2": (.5, .5, 0, 0, 0, 0),
    "T3": (.25, .25, .5, 0, 0, 0),
    "T4": (.25, .25, 0, .5, 0, 0),
    "T5": (.2, .2, 0, .4, .2, 0),
    "T6": (.2, .2, 0, .30, .15, .15),
    "T7": (.15, .15, .2, .2, .15, .15),
    "T8": (.4, .25, .2, 0, .1, .05),
}
ETF_RULE = "https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml"
SZ_RULE = "https://investor.szse.cn/knowledge/fund/trade/t20171113_538865.html"
GOLD_QUOTE = "https://cn.investing.com/etfs/huaan-yi-fu-gold-historical-data"
GOLD_CONFIRM = "https://www.lixinger.com/equity/fund/detail/sh/518880/518880/valuation/fitting"
US_QUOTE = "https://cn.investing.com/etfs/bosera-sp-500-qdii-historical-data"
US_CONFIRM = "https://www.lixinger.com/equity/fund/detail/sh/513500/513500/net-values?metrics-name=nv"
CORRELATIONS = "project/results_stage6/asset_research_b2/b2_2_correlations.csv"
RED_A = "https://www.hongdianfund.com/FundAnnouncement/Detail/007466/0000000000001t259r"
RED_C = "https://hongdianfund.com/FundAnnouncement/Detail/007467/0000000000001t259s"
FUND_RULES = {
    **PRODUCTS,
    "007466": dict(buy=.012, service=0, red=lambda d: .015 if d < 7 else
                   (.005 if d < 365 else (.0025 if d < 730 else 0)), source=RED_A),
    "007467": dict(buy=0, service=.0025, red=lambda d: .015 if d < 7 else
                   (.001 if d < 30 else 0), source=RED_C),
}
ETF_PROFILES = {"low": (1, 0, 0), "base": (3, 5, 2), "high": (10, 5, 5)}
EVIDENCE = {
    "E1": "Frozen point quote, lot rule; broker fees/availability assumed",
    "E2": "Two published point quotes, lot rule; broker fees/availability assumed",
    "E3": "Published fee schedule; channel minimum/availability/limits unknown",
    "E4": "Constructed frictionless amount reference",
    "E0": "Missing comparable modeled tool",
}


@dataclass(frozen=True)
class Tool:
    code: str
    asset: str
    kind: str
    evidence: str
    source: str
    constraints: tuple[str, ...]
    price: float | None = None
    corroboration: str = ""
    buy_rule: str = ""

    @property
    def lot_value(self):
        if self.price is None:
            raise ValueError("quote required for market lots")
        return self.price * 100


def tools_catalog():
    prices = {**get_prices(), "518880": 7.428, "513500": 2.560}
    tools = {}
    for asset, code in zip(ASSETS, ("159915", "512890", "511010", None, "518880", "513500")):
        if code is None:
            continue
        quote_source, second = {
            "518880": (GOLD_QUOTE, GOLD_CONFIRM), "513500": (US_QUOTE, US_CONFIRM)
        }.get(code, (SOURCE.get(code), ""))
        risks = ("broker_commission_and_channel", "execution_price_and_spread")
        if code == "513500":
            risks += ("qdii_premium_halt_fx_and_quota",)
        tools[code] = Tool(code, asset, "etf", "E2" if second else "E1", quote_source,
                           risks, prices[code], second, SZ_RULE if code == "159915" else ETF_RULE)
    for asset, codes in zip(ASSETS, (
        ("110026", "004744"), ("007466", "007467"), (), ("007364", "007365"),
        ("000216", "000217"), ("050025", "006075"),
    )):
        for code in codes:
            risks = ("subscription_minimum_and_precision", "channel_limits_and_access",
                     "confirmation_and_settlement", "effective_operating_expenses")
            if asset == "us500":
                risks += ("qdii_quota_and_fx",)
            tools[code] = Tool(code, asset, "fund", "E3", FUND_RULES[code]["source"], risks)
    return tools


def mapping(catalog, system, share="C"):
    if system == "ideal":
        return {a: Tool("ideal_" + a, a, "ideal", "E4", "artificial", ()) for a in ASSETS}
    etfs = {t.asset: t for t in catalog.values() if t.kind == "etf"}
    funds = {}
    for t in catalog.values():
        if t.kind == "fund":
            funds.setdefault(t.asset, []).append(t)
    chosen_funds = {asset: variants[share == "C"] for asset, variants in funds.items()}
    if system == "etf":
        return etfs
    if system == "fund":
        return chosen_funds
    if system == "mixed":
        return {**chosen_funds, **{a: etfs[a] for a in ("dividend", "bond_mid_gov")}}
    raise ValueError(f"unknown system {system}")


def prior_risk_evidence():
    with (ROOT / CORRELATIONS).open(encoding="utf-8-sig", newline="") as stream:
        pairs = list(csv.DictReader(stream))
    labels = {"创业板ETF", "红利低波ETF", "国债ETF511010", "007364", "006646"}
    return [r for r in pairs if {r["a"], r["b"]} <= labels]


def threshold_for_b(price, commission_bp, floor, slip_bp, threshold):
    """Extend the previous positive-threshold domain for diagnostics only."""
    if threshold == 0:
        if price <= 0 or min(commission_bp, floor, slip_bp) < 0:
            raise ValueError("invalid zero-threshold inputs")
        return price * 100 if commission_bp == floor == slip_bp == 0 else None
    return economic_threshold(price, commission_bp, floor, slip_bp, threshold)
