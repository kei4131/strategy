"""Record covered economic inputs and leave unsupported long-run analyses unavailable."""

from hashlib import sha256
from pathlib import Path

import pandas as pd

from .config import CUTOFF, METHODOLOGY


CSI_INDICATOR = ("https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
                 "autofile/indicator/H30269indicator.xls")
CNI_QUOTES = "https://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat"
LIXINGER = "https://www.lixinger.com/api/open-api/html-doc/cn/index/fundamental"
INDUSTRY_2025 = "https://www.cnindex.com.cn/zh_information/notices_news/2025/202506/P020250603604075035294.pdf"
METHOD_2025 = "https://www.cnindex.com.cn/zh_information/notices_news/2025/202504/P020250430699202475116.pdf"
METHOD_2026 = "https://www.cnindex.com.cn/zh_information/notices_news/2026/202611/P020261106683336733126.pdf"


def assess_valuation(snapshot: Path | None):
    rows, hashes = [], {}
    values = pd.DataFrame()
    if snapshot:
        values = pd.read_csv(snapshot, dtype={"code": str}, parse_dates=["date"])
        if values.duplicated(["date", "code", "metric", "p_basis"]).any():
            raise ValueError("Duplicate valuation snapshot rows")
        if (values.date > CUTOFF).any() or not values.code.eq("H30269").all():
            raise ValueError("Unexpected date or index in the archived CSI valuation extract")
        hashes[snapshot.name] = sha256(snapshot.read_bytes()).hexdigest()
        original = snapshot.with_name("csi_indicator.raw")
        if original.is_file():
            hashes[original.name] = sha256(original.read_bytes()).hexdigest()
    metrics = ("PE", "PB", "dividend_yield")
    for code, metric in ((code, metric) for code in ("399006", "H30269") for metric in metrics):
        observed = values[(values.code == code) & (values.metric == metric)] if len(values) else values
        valid = observed.dropna(subset=["value"]) if len(observed) else observed
        count = valid.date.nunique() if len(valid) else 0
        reason = ("official CNI long quotation endpoint has no valuation fields; official listing exposes snapshot"
                  if code == "399006" else "CSI indicator sheet has no PB field" if metric == "PB" else
                  "official CSI sheet has limited recent dates and two share-base definitions" if count else
                  "no archived CSI valuation snapshot supplied")
        rows.append(dict(code=code, metric=metric, n_dates=count, n_rows=len(valid),
                         start=valid.date.min() if count else pd.NaT, end=valid.date.max() if count else pd.NaT,
                         invalid_or_missing=len(observed)-len(valid),
                         nonpositive=int(valid.value.le(0).sum()) if count else 0,
                         source=CSI_INDICATOR if code == "H30269" else CNI_QUOTES,
                         status="partial" if count else "unavailable", reason=reason))
    rows.extend([
        dict(code="both", metric="vendor_comparable_valuation", n_dates=0, status="unavailable", source=LIXINGER,
             reason="provider requires authenticated token; no point-in-time cross-index dataset"),
        dict(code="399006", metric="methodology", n_dates=2, status="available", source=METHOD_2025,
             reason="official 2025-06-16 ESG and 20% cap revision; 2026-12-14 change is after cutoff"),
        dict(code="399006", metric="historical_sector_snapshot", n_dates=1, status="partial",
             source=INDUSTRY_2025, reason="official release reports selected sector weights for 2025 rebalance only"),
        dict(code="H30269", metric="methodology", status="available", source=METHODOLOGY["dividend"],
             reason="current published methodology and publication date"),
        dict(code="both", metric="point_in_time_holdings_and_sector_weights", n_dates=0, status="unavailable",
             source=f"{METHODOLOGY['growth']} | {METHODOLOGY['dividend']}",
             reason="no continuous comparable dated weights and historical industry classifications verified"),
    ])
    analysis = [
        dict(question="relative_PE_vs_ratio_and_future_return", variable="log(PE_G/PE_D)",
             status="unavailable", paired_n=0,
             treatment="same earnings period and aggregation; require both PE positive; no fill"),
        dict(question="relative_PB_vs_ratio_and_future_return", variable="log(PB_G/PB_D)",
             status="unavailable", paired_n=0,
             treatment="same vintage and aggregation; require both PB positive; no fill"),
        dict(question="dividend_yield_spread_vs_ratio_and_future_return", variable="yield_G-yield_D",
             status="unavailable", paired_n=0,
             treatment="same trailing window and share-base; use percentages in common units; preserve zeros"),
        dict(question="sector_weights_vs_breaks", variable="industry weight differences",
             status="unavailable", paired_n=0,
             treatment="rebalance-date historical weights, no backcast from latest holdings"),
        dict(question="methodology_versions", variable="effective date and index design",
             status="documented_no_attribution", paired_n=0, treatment=f"{METHOD_2025} | {METHOD_2026} | {INDUSTRY_2025}"),
        dict(question="relative_reinvestment", variable="Δlog(TR_G/TR_D)−Δlog(P_G/P_D)",
             status="measured", treatment="see index_return_decomposition.csv; not a yield series"),
    ]
    return pd.DataFrame(rows), pd.DataFrame(analysis), hashes


def diagnostics():
    rows = [
        ("data_quality", "paired session gaps, duplicates, index actions", "daily observed close and data_coverage.csv",
         "recheck vendor vs calendar and cutoff before interpreting statistics"),
        ("data_quality", "ETF splits/dividends or unexpected factor changes", "Stage 4 frozen company actions and cross-source audit",
         "investigate on primary notices; index and ETF mechanisms are separate"),
        ("insufficient_evidence", "nonoverlapping extreme episodes", "independent_events.csv by horizon and side",
         "review sample counts and truncation before reading p-values"),
        ("insufficient_evidence", "AR(1) half-life identifiable", "phi interval plus residual Ljung–Box, mean_reversion.csv",
         "treat an interval reaching one or an inadequate model as unreliable"),
        ("statistical_change", "rolling log ratio mean, range and ADF/KPSS pattern", "750/1250/1750 trailing sessions",
         "compare forms and adjacent windows; serially dependent windows"),
        ("statistical_change", "rolling beta and admissibility of Engle–Granger", "cointegration_tests and rolling_statistics.csv",
         "compare directions, deterministic form and integration diagnostics"),
        ("statistical_change", "AR(1) coefficient, serial correlation and retrospective break", "rolling_statistics and structural_breaks.csv",
         "audit changes across multiple windows; retrospective break dates are descriptive"),
        ("economic_change", "relative price vs total-return wedge", "index_return_decomposition.csv and rolling levels",
         "monitor dividend-reinvestment gap and index methodology changes"),
        ("economic_change", "point-in-time relative valuations and industry exposure", "valuation_coverage.csv",
         "reserve until comparable historical publication dates, definitions and weights are verified"),
    ]
    return pd.DataFrame(rows, columns=["category", "variable", "measurement", "research_review"])
