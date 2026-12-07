"""Asset, instrument, share class and series are independent identifiers."""
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/"
B2 = "project/results_stage6/asset_research_b2/"
RAW = B2+"raw/"
BOND = "project/results_stage5/portfolio_data/market/"
MARKET4 = "project/results_stage4/source_data/"

ASSETS = {
    "CN_GROWTH": ("equity", "domestic_growth", "not_applicable", "growth", "EQ_GROWTH"),
    "CN_DIV": ("equity", "domestic_dividend_low_vol", "not_applicable", "dividend", "EQ_DIV"),
    "CN_300": ("equity", "CSI300", "not_applicable", "cn300", "EQ_CN"),
    "CN_500": ("equity", "CSI500", "not_applicable", "cn500", "EQ_CN"),
    "CN_A500": ("equity", "CSIA500", "not_applicable", "a500", "EQ_CN"),
    "GOV_MID": ("bond", "central_government", "3–5y / ETF approx. 5y", "bond_mid_gov", "BOND_GOV"),
    "POLICY_SHORT": ("bond", "policy_bank", "1–3y", "bond_short_policy", "BOND_POLICY"),
    "POLICY_LONG": ("bond", "policy_bank", "7–10y", "bond_long_policy", "BOND_POLICY"),
    "GOV_POLICY_SHORT": ("bond", "government_and_policy_bank", "0–3y", "511580_post", "BOND_SHORT"),
    "POLICY_MID_OLD": ("bond", "policy_bank", "3–5y", "511580_pre", "BOND_POLICY"),
    "CREDIT_SHORT": ("bond", "credit_and_rate_mix", "short", "credit_short", "BOND_CREDIT"),
    "GOLD": ("commodity", "gold_spot_exposure", "not_applicable", "gold", "GOLD"),
    "US_500": ("equity", "SP500", "not_applicable", "us500", "EQ_US"),
    "US_100": ("equity", "NASDAQ100", "not_applicable", "nasdaq100", "EQ_US_GROWTH"),
    "FX_USDCNY": ("fx", "CNY_per_USD", "not_applicable", "DEXCHUS", "FX"),
    "CASH_INV": ("cash", "investment_cash_only", "on_demand_model", "cash", "CASH_INV"),
}
TOOLS = [
    ("159915","ETF","CN_GROWTH"),("110026","A","CN_GROWTH"),("004744","C","CN_GROWTH"),
    ("512890","ETF","CN_DIV"),("007466","A","CN_DIV"),("007467","C","CN_DIV"),
    ("510300","ETF","CN_300"),("460300","A","CN_300"),("006131","C","CN_300"),
    ("510500","ETF","CN_500"),("159338","ETF","CN_A500"),
    ("511010","ETF","GOV_MID"),("511520","ETF","POLICY_LONG"),("007364","A","POLICY_SHORT"),
    ("007365","C","POLICY_SHORT"),("511580_pre","ETF","POLICY_MID_OLD"),
    ("511580_post","ETF","GOV_POLICY_SHORT"),("006646","A","CREDIT_SHORT"),
    ("518880","ETF","GOLD"),("000216","A","GOLD"),("000217","C","GOLD"),
    ("513500","ETF","US_500"),("050025","A","US_500"),("006075","C","US_500"),
    ("513100","ETF","US_100"),("CASH_MODEL","model","CASH_INV"),
]


@dataclass(frozen=True)
class Series:
    series: str
    asset: str
    instrument: str
    layer: str
    basis: str
    currency: str
    calendar: str
    path: str
    value: str = "close"
    date: str = "date"
    source: str = ""
    crosscheck: str = "none"
    actions: str = "not_applicable"
    dividend: str = "excluded"
    embedded_fees: str = "no"
    adjusted: str = "no"
    clock: str = "label_only"
    use: str = "descriptive"
    gap: str = ""


def registry():
    entries = []
    def add(*args, **kwargs):
        entries.append(Series(*args, **kwargs))
    for id_, asset, file, provider in [
        ("GROWTH_PRICE","CN_GROWTH",FROZEN+"399006.csv","CNI/frozen"),
        ("DIV_PRICE","CN_DIV",FROZEN+"H30269.csv","CSI/frozen"),
        ("CN300_PRICE","CN_300",RAW+"sina_sh000300.csv","Sina"),
        ("CN500_PRICE","CN_500",RAW+"sina_sh000905.csv","Sina"),
        ("A500_PRICE","CN_A500",RAW+"sina_sh000510.csv","Sina"),
    ]:
        add(id_,asset,file.rsplit("/",1)[-1].split(".")[0],"L1","price","CNY","CN",file,
            source=provider,clock="cn_close_model",use="price_description",
            gap="pre-launch backcast before 2024-09-23" if id_=="A500_PRICE" else "price series excludes dividends")
    for id_, asset, file, provider in [
        ("GROWTH_TR","CN_GROWTH",MARKET4+"cni_399606.csv","CNI 399606"),
        ("DIV_TR","CN_DIV",MARKET4+"csi_H20269.csv","CSI H20269"),
        ("GOV_WEALTH","GOV_MID",BOND+"cb_gov_3_5.csv","ChinaBond 3–5y"),
        ("CN300_TR","CN_300","@h00300.json","CSI H00300"),
    ]:
        add(id_,asset,provider,"L1","wealth_index" if asset=="GOV_MID" else "total_return_index",
            "CNY","CN",file,source=provider,dividend="in_index",adjusted="economic_index",
            crosscheck="provider_definition_plus_prior_review" if not file.startswith("@") else "provider_definition_only",
            clock="cn_close_model",use="conditional_index_research" if id_=="CN300_TR" else "theory",
            gap=("official CSI total return; independently unverified; conditional index research only"
                 if id_=="CN300_TR" else "not investable; check release, historical coverage and time"))
    for code,asset,source in [
        ("159915","CN_GROWTH",FROZEN+"etf_159915_raw.csv"),("512890","CN_DIV",FROZEN+"etf_512890_raw.csv"),
        ("511010","GOV_MID",BOND+"511010_unadjusted.csv"),("511520","POLICY_LONG",BOND+"511520_unadjusted.csv"),
        ("510300","CN_300","@510300_*.json"),("518880","GOLD","@518880_*.json"),
        ("513500","US_500","@513500_*.json"),
    ]:
        verified=not source.startswith("@")
        add("ETF_"+code,asset,code,"L3","raw_etf_economic","CNY","CN",source,
            source="frozen prints and 5.4 evidence" if verified else "Tencent unadjusted day",
            crosscheck="prior_audited_quote_actions" if verified else "local NAV diagnostic and cutoff quote",
            actions="audited_scope" if verified else "partial_independent",
            dividend="reinvest_assumption",embedded_fees="embedded_in_tool_price",
            clock="cn_close_model",use="historical_execution_proxy" if verified else "conditional_tool_description",
            gap="point-in-time availability not recorded; account execution limits not observed")
    for code,asset in [("007364","POLICY_SHORT"),("510300","CN_300"),("518880","GOLD"),
                       ("513500","US_500"),("510500","CN_500"),("159338","CN_A500"),("513100","US_100"),
                       ("511580_pre","POLICY_MID_OLD"),("511580_post","GOV_POLICY_SHORT")]:
        add("NAV_"+code,asset,code,"L2","unit_nav_economic","CNY","LABEL",RAW+code[:6]+"_unit.csv",
            value="value",source="B2-1 Eastmoney NAV and B2 action evidence",
            crosscheck="manager_annual_subset",actions="partial_independent",dividend="reinvest_assumption",
            embedded_fees="yes",use="conditional_hold",gap="NAV publication timestamp unavailable")
    for code,asset in [("460300","CN_300"),("006131","CN_300"),
                       ("007365","POLICY_SHORT"),("000216","GOLD"),("000217","GOLD"),
                       ("050025","US_500"),("006075","US_500")]:
        add("UNIT_"+code,asset,code,"L2","unit_nav_only","CNY","LABEL","@"+code+".js",
            value="value",source="Eastmoney public NAV script",embedded_fees="yes",
            use="nav_description",gap="full actions and point-in-time disclosure not independently verified")
    for code,asset in [("510300","CN_300"),("518880","GOLD"),("513500","US_500")]:
        add("CUM_"+code,asset,code,"L2","cumulative_nav_reference","CNY","LABEL",RAW+code+"_cum.csv",
            value="value",source="B2-1 cumulative NAV reference",dividend="vendor_cumulative_not_reinvestment",
            embedded_fees="yes",clock="label_only",use="reference_only",
            gap="cumulative NAV is not a reinvested economic total return")
    add("NAV_006646","CREDIT_SHORT","006646","L2","unit_nav_economic","CNY","LABEL",
        "project/results_stage6/cash_bond/raw/006646_unit_nav_eastmoney.csv",
        source="6.3.2-B1 NAV and official dividend review",crosscheck="prior_annual_and_dividend_checks",
        actions="audited_scope",dividend="reinvest_assumption",embedded_fees="yes",use="conditional_hold",
        gap="confirmation and disclosure times not audited")
    add("CN_GOLD","GOLD","Au99.99","L1","spot_price","CNY","LABEL",RAW+"sge_au9999.csv",
        source="SGE via archived data",use="price_description",gap="CNY/g; benchmark observation clock not validated")
    add("USD_GOLD_MONTH","GOLD","World Bank Pink Sheet","L1","monthly_average_price","USD","MONTH",
        "@gold_monthly.xlsx",source="World Bank Pink Sheet (USD/troy oz)",crosscheck="published_monthly_bulletin",
        use="price_description",gap="monthly average, no daily information or pricing")
    for name, asset in (("SP500","US_500"),("NASDAQ100","US_100"),("DEXCHUS","FX_USDCNY")):
        add(name,asset,name,"L1","fx_level" if name=="DEXCHUS" else "price",
            "CNY/USD" if name=="DEXCHUS" else "USD","FX" if name=="DEXCHUS" else "US",
            RAW+"fred_"+name+".csv",value=name,date="observation_date",source="FRED "+name,
            clock="ny_noon_observation" if name=="DEXCHUS" else "us_scheduled_close",
            use="price_description",gap="publication timestamp unknown")
    add("SP500_CNY","US_500","SP500*DEXCHUS","L1","cny_price_proxy","CNY","US","derived",
        source="FRED SP500 × DEXCHUS CNY/USD",clock="us_scheduled_close",
        use="price_description",gap="US close vs FX noon; no assumption on release visibility")
    add("CASH_ZERO","CASH_INV","CASH_MODEL","L4","cash_zero_assumption","CNY","CN","derived",
        source="explicit assumed cash 0%; CN calendar",embedded_fees="not_applicable",
        clock="cn_close_model",use="synthetic_control",gap="no deposit or money market fund yield")
    return entries
