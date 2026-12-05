from dataclasses import asdict, replace

import pandas as pd

from .backtest import performance, run_backtest
from .config import EXECUTION, HOLDOUT_START, STRATEGY
from .indicator import calculate_percentiles
from .signal import mark_candidates


def period_results(daily):
    return {
        "full": performance(daily),
        "pre_holdout": performance(daily.loc[daily["date"] < HOLDOUT_START]),
        "holdout": performance(daily.loc[daily["date"] >= HOLDOUT_START]),
    }


def sensitivity(indices, market, baseline):
    # Change one setting (or one symmetric threshold pair) per predeclared experiment.
    cases = [
        ("baseline", STRATEGY, EXECUTION),
        ("window_1000", replace(STRATEGY, window=1000), EXECUTION),
        ("window_1500", replace(STRATEGY, window=1500), EXECUTION),
        ("confirm_3", replace(STRATEGY, confirmation_days=3), EXECUTION),
        ("confirm_7", replace(STRATEGY, confirmation_days=7), EXECUTION),
        ("thresholds_narrower", replace(
            STRATEGY, growth_all=0.08, dividend_all=0.92, growth_recent=0.12, dividend_recent=0.88,
        ), EXECUTION),
        ("thresholds_wider", replace(
            STRATEGY, growth_all=0.12, dividend_all=0.88, growth_recent=0.18, dividend_recent=0.82,
        ), EXECUTION),
        ("includes_today", replace(STRATEGY, include_today=True), EXECUTION),
        ("zero_cost", STRATEGY, replace(EXECUTION, commission_bps=0, slippage_bps=0)),
        ("double_cost", STRATEGY, replace(EXECUTION, commission_bps=6, slippage_bps=4)),
    ]
    rows = []
    for label, rules, execution in cases:
        if label == "baseline":
            daily = baseline
        else:
            indicators = calculate_percentiles(indices, rules.window, include_today=rules.include_today)
            daily, _ = run_backtest(mark_candidates(indicators, rules), market, execution)
        for segment, metrics in period_results(daily).items():
            rows.append({
                "scenario": label, "period": segment, **asdict(rules),
                "one_way_cost_bps": execution.commission_bps + execution.slippage_bps, **metrics,
            })
    return pd.DataFrame(rows)


def plot_signals(data, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter

    fig, (ratio_plot, all_plot, recent_plot) = plt.subplots(
        3, 1, sharex=True, figsize=(12, 8), layout="constrained"
    )
    dates = data["date"]
    ratio_plot.plot(dates, data["ratio"], color="#273b57", linewidth=1)
    for direction, color, marker, label in [
        ("growth", "#087d79", "^", "Target growth"), ("dividend", "#b45b21", "v", "Target dividend"),
    ]:
        signals = data.loc[data["signal"].eq(direction)]
        ratio_plot.scatter(signals["date"], signals["ratio"], color=color, marker=marker, s=55,
                           label=label, zorder=4)
    ratio_plot.set(title="Index ratio and confirmed target changes", ylabel="399006 / H30269")
    ratio_plot.legend(loc="upper left")
    for ax, column, label, low, high in [
        (all_plot, "percentile_all", "Expanding rank", STRATEGY.growth_all, STRATEGY.dividend_all),
        (recent_plot, "percentile_5y", "1,250-session rank", STRATEGY.growth_recent, STRATEGY.dividend_recent),
    ]:
        ax.plot(dates, data[column], color="#365b81", linewidth=0.85)
        ax.axhline(low, color="#087d79", linestyle="--", linewidth=1)
        ax.axhline(high, color="#b45b21", linestyle="--", linewidth=1)
        ax.set(ylabel=label, ylim=(-0.04, 1.04))
        ax.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
    warmup = data.loc[data["percentile_5y"].isna(), "date"]
    if len(warmup):
        recent_plot.axvspan(dates.iloc[0], warmup.iloc[-1], color="#aab6c1", alpha=0.22)
        recent_plot.text(0.06, 0.5, "Window warm-up", transform=recent_plot.transAxes, color="#425466")
    for ax in (ratio_plot, all_plot, recent_plot):
        ax.grid(axis="y", alpha=0.22)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_portfolio(daily, benchmarks, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (equity, position) = plt.subplots(
        2, 1, sharex=True, figsize=(12, 7), height_ratios=(3, 1), layout="constrained"
    )
    dates = daily["date"]
    equity.plot(dates, daily["nav"], color="#253b5a", linewidth=1.55, label="Rotation")
    equity.plot(dates, benchmarks["growth"]["nav"], color="#087d79", alpha=0.8, label="159915 buy and hold")
    equity.plot(dates, benchmarks["dividend"]["nav"], color="#b45b21", alpha=0.8, label="512890 buy and hold")
    equity.set(title="ETF portfolio and buy-and-hold benchmarks", ylabel="Net asset value (CNY)")
    equity.legend(loc="upper left")
    state = daily["position"].map({"cash": 0, "growth": 1, "dividend": 2})
    position.step(dates, state, where="post", color="#253b5a")
    position.set(ylim=(-0.25, 2.25), yticks=[0, 1, 2], yticklabels=["Cash", "159915", "512890"],
                 ylabel="Position")
    for ax in (equity, position):
        ax.axvline(pd.Timestamp(HOLDOUT_START), color="#6b7180", linestyle="--", linewidth=1)
        ax.grid(axis="y", alpha=0.22)
    equity.text(pd.Timestamp(HOLDOUT_START) + pd.Timedelta(days=23), 0.04, "Holdout begins",
                transform=equity.get_xaxis_transform(), color="#595e6b")
    fig.savefig(path, dpi=150)
    plt.close(fig)
