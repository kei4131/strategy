"""Apply one common historical ETF covariance window to the three compatible exact exposures."""
import numpy as np
import pandas as pd

RISK_SOURCE = "project/results_stage5/portfolio_risk/asset_returns.csv.gz"
ASSETS = ["growth", "dividend", "bond_mid_gov"]


def common_observations(path):
    panel = pd.read_csv(path, parse_dates=["date"])
    strict = panel.loc[(panel.scope == "etf_main") & (panel.kind == "strict")
                       & (panel.interval_sessions == 1), ["date", "growth", "dividend", "bond"]]
    strict = strict.dropna().rename(columns={"bond": "bond_mid_gov"})
    if (len(strict) < 2 or strict.date.duplicated().any()
            or not np.isfinite(strict[ASSETS].to_numpy()).all()):
        raise ValueError("invalid common historical sample")
    return strict


def historical_risk(path, portfolios, holdings):
    strict = common_observations(path)
    covariance = strict[ASSETS].cov().to_numpy() * 252
    individual = np.sqrt(np.diag(covariance))
    result = []
    eligible = portfolios.query("case == 'core' & system == 'etf' & result_available & target in ['T1','T2','T3']")
    groups = holdings[holdings.scenario_id.isin(eligible.scenario_id)].groupby("scenario_id")
    for row in eligible.itertuples():
        values = groups.get_group(row.scenario_id).set_index("asset").actual_weight_net
        w = values.reindex(ASSETS, fill_value=0).to_numpy()
        var = float(w @ covariance @ w)
        vol = np.sqrt(var)
        shares = (w*(covariance @ w)/var) if var > 0 else [None]*len(ASSETS)
        result.append(dict(scenario_id=row.scenario_id, observations=len(strict),
                           begin=strict.date.min().date(), end=strict.date.max().date(),
                           volatility_annualized=vol, diversification_ratio=(w @ individual)/vol if vol else None,
                           **{f"{a}_variance_share": v for a, v in zip(ASSETS, shares)},
                           evidence="5.4.3 same three ETFs at jointly valid return endpoints; weights fixed; cash zero variance"))
    return pd.DataFrame(result)
