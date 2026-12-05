"""Static figures for the Markdown report."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter, StrMethodFormatter
import numpy as np
import pandas as pd

from src.config import HOLDOUT_START, STRATEGY

from .analysis import drawdowns
from .engine import STRATEGIES


COLORS = dict(zip(STRATEGIES, ("#af5b35", "#428377", "#796b90", "#253957", "#1b72aa")))
HOLDOUT = pd.Timestamp(HOLDOUT_START)


def save(fig, folder, name):
    fig.savefig(folder / name, dpi=150, facecolor="white")
    plt.close(fig)


def history_axis(ax):
    ax.grid(axis="y", color="#e2e7ed", linewidth=.8)
    ax.set_axisbelow(True)
    ax.axvline(HOLDOUT, color="#617180", linestyle="--", linewidth=1)
    ax.spines[["top", "right"]].set_visible(False)


def plot_curves(experiments, folder):
    for kind in ("nav", "drawdown"):
        fig, ax = plt.subplots(figsize=(11, 5.5), layout="constrained")
        for key, (daily, _) in experiments.items():
            series = daily["nav"] if kind == "nav" else drawdowns(daily)
            ax.plot(daily["date"], series, color=COLORS[key], label=STRATEGIES[key],
                    linewidth=1.7 if key.startswith("rotation") else 1.15)
        history_axis(ax)
        if kind == "nav":
            ax.set(title="Five strategies on the same ETF history", ylabel="Closing portfolio value (CNY)")
            ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        else:
            ax.set(title="Drawdown from each strategy’s prior closing high", ylabel="Drawdown")
            ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.legend(loc="best", ncols=2, frameon=False)
        save(fig, folder, f"{kind}.png")


def plot_weights(daily, fills, folder):
    fig, ax = plt.subplots(figsize=(11, 4.6), layout="constrained")
    dates = daily["date"]
    ax.stackplot(dates, daily["growth_weight"], daily["dividend_weight"], daily["cash_weight"],
                 colors=["#81aac8", "#99c9b8", "#e2e7ed"], labels=["159915", "512890", "Cash"])
    post_targets = fills.set_index("date")["target_growth"].reindex(dates).ffill().fillna(0)
    ax.step(dates, post_targets, where="post", color="#253957", linewidth=1.2, linestyle="--",
            label="Last 159915 target")
    history_axis(ax)
    ax.set(title="75/25 rotation | closing weights and last execution target",
           ylabel="Portfolio weight", ylim=(0, 1.02))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.legend(loc="center left", bbox_to_anchor=(1.005, .5), frameon=False)
    save(fig, folder, "weights.png")


def plot_annual(yearly, folder):
    fig, ax = plt.subplots(figsize=(12, 5.6), layout="constrained")
    pivot = yearly.pivot(index="year", columns="strategy", values="total_return")
    x = np.arange(len(pivot))
    for i, key in enumerate(STRATEGIES):
        ax.bar(x + (i - 2) * .16, pivot[key], .15, color=COLORS[key], label=STRATEGIES[key])
    labels = [f"{year}*" if i in (0, len(x) - 1) else str(year) for i, year in enumerate(pivot.index)]
    ax.set(title="Calendar-year returns | * partial year", ylabel="Compounded total return",
           xticks=x, xticklabels=labels)
    ax.axhline(0, color="#607181", linewidth=1)
    bottom, top = ax.get_ylim()
    ax.set_ylim(bottom, top + .13 * (top - bottom))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.grid(axis="y", color="#e2e7ed")
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", ncols=3, frameon=False)
    save(fig, folder, "annual_returns.png")


def plot_signals(indicators, trades, folder):
    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(12, 7.4), layout="constrained")
    for ax, field, title in zip(axes, ("ratio", "percentile_all", "percentile_5y"),
                                ("399006 / H30269", "Expanding rank", "1,250-session rank")):
        ax.plot(indicators["date"], indicators[field], color="#294d69", linewidth=.9)
        ax.set_ylabel(title)
        ax.grid(axis="y", color="#e2e7ed")
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    warmup = indicators.loc[indicators["percentile_5y"].isna(), "date"]
    if not warmup.empty:
        axes[2].axvspan(warmup.iloc[0], warmup.iloc[-1], color="#e5eaf0", label="Warm-up")
        axes[2].legend(loc="center left", frameon=False)
    for ax, low, high in ((axes[1], STRATEGY.growth_all, STRATEGY.dividend_all),
                          (axes[2], STRATEGY.growth_recent, STRATEGY.dividend_recent)):
        ax.axhline(low, color="#358478", linestyle="--", linewidth=1)
        ax.axhline(high, color="#ad6342", linestyle="--", linewidth=1)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    ratio = indicators.set_index("date")["ratio"]
    for reason, marker, color in (("growth", "^", "#238173"), ("dividend", "v", "#b65831")):
        subset = trades.loc[trades["reason"].eq(reason)]
        axes[0].scatter(subset["signal_date"], ratio.loc[subset["signal_date"]],
                        s=47, color=color, marker=marker, zorder=5, label=f"{reason.title()} confirmation")
    axes[0].scatter(trades["date"], ratio.loc[trades["date"]], s=37, facecolors="none",
                    edgecolors="#192739", marker="o", zorder=6, label="Next-open fill date")
    axes[0].set_title("Index ratio, percentile thresholds and ETF event dates")
    axes[0].legend(loc="upper left", frameon=False, ncols=2)
    save(fig, folder, "ratio_and_signals.png")


def plot_contributions(stages, folder):
    labels = {"cash": "Cash", "growth": "Growth tilt", "dividend": "Dividend tilt"}
    fig, ax = plt.subplots(figsize=(11, 5.4), layout="constrained")
    offset = {"rotation_100": -.18, "rotation_75": .18}
    for key, group in stages.groupby("strategy", sort=False):
        x = np.arange(len(group))
        ax.bar(x + offset[key], group["profit_cny"], .34, color=COLORS[key], label=STRATEGIES[key])
        subtitle = [f"{labels[row.state]}\n{row.entry_date:%Y-%m-%d}" for row in group.itertuples()]
        ax.set(xticks=x, xticklabels=subtitle)
    ax.axhline(0, color="#607181", linewidth=1)
    ax.set(title="Additive P&L by holding stage", ylabel="Change in portfolio value (CNY)")
    ax.grid(axis="y", color="#e2e7ed")
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False)
    save(fig, folder, "stage_contributions.png")
