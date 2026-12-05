"""Static figures for the stage-four report."""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import PercentFormatter
import numpy as np

from .experiments import MEASURES


COLORS = ("#284570", "#0e8177", "#a75632", "#755f9d", "#687985", "#a48c39")
UNITS = {"cagr": "CAGR", "max_drawdown": "MDD", "sharpe": "Sharpe"}


def font():
    fonts = Path("C:/Windows/Fonts")
    for name in ("msyh.ttc", "simhei.ttf"):
        path = fonts / name
        if path.is_file():
            font_manager.fontManager.addfont(path)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=path).get_name()
            break
    plt.rcParams["axes.unicode_minus"] = False


def draw(fig, destination, name):
    fig.savefig(destination / f"{name}.png", dpi=140, facecolor="white")
    plt.close(fig)


def tidy(ax, percent=False):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e3e9ef")
    ax.set_axisbelow(True)
    if percent:
        ax.xaxis.set_major_formatter(PercentFormatter(1))


def cross_plot(errors, destination):
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.8), layout="constrained")
    h_source = "tv_H30269" if "tv_H30269" in errors["source"].values else "em_H30269"
    selection = {"399006": "cni_399006", "H30269": h_source, "159915": "tx_159915", "512890": "tx_512890"}
    for ax, (code, source) in zip(axes.flat, selection.items()):
        rows = errors.loc[errors["code"].eq(code) & errors["source"].eq(source) & errors["field"].eq("close")]
        ax.set(title=code, ylabel="备选 − 基准")
        if rows.empty:
            ax.text(.5, .5, "备选源无可用行情", ha="center", transform=ax.transAxes)
        else:
            ax.plot(rows["date"], rows["difference"], color=COLORS[0], linewidth=.75)
            ax.axhline(0, color="#8591a0", linewidth=.7)
        tidy(ax)
    draw(fig, destination, "source_close_differences")


def history_plot(daily, destination):
    palette = {
        "price_index_theory": ("价格指数", "#2d507e"), "total_index_theory": ("全收益指数 · 价格信号", "#0e8177"),
        "total_index_signal": ("全收益指数 · 全收益信号", "#8962a6"),
        "etf_extended_open": ("ETF · 延长预热 · 次日开盘", "#ae5b32"),
        "etf_extended_close": ("ETF · 延长预热 · 次日收盘", "#9a9149"),
        "etf_frozen_open": ("ETF · 冻结规则", "#596e7a"),
    }
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.5), layout="constrained")
    for ax, period, title in zip(axes, ("long", "joint"), ("长周期指数理论", "ETF 可比较区间")):
        used = daily.loc[(daily["period"] == period) & (daily["strategy"] == "rotation_75")]
        for exp, rows in used.groupby("experiment", sort=False):
            if exp not in palette:
                continue
            label, color = palette[exp]
            ax.plot(rows["date"], rows["nav"] / 100_000, label=label, color=color, linewidth=1.2)
        ax.set(title=title, ylabel="初始本金倍数")
        ax.legend(frameon=False, fontsize=8, loc="upper left")
        tidy(ax)
    draw(fig, destination, "long_history")


def grid_plots(grid, destination):
    base = grid.loc[grid.baseline_parameters].iloc[0]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.4), layout="constrained")
    for ax, key in zip(axes, MEASURES):
        ax.hist(grid[key].dropna(), bins=45, color=COLORS[0], alpha=.75)
        ax.axvline(base[key], color=COLORS[2], linewidth=2, label="固定参数")
        ax.set(xlabel=UNITS[key], ylabel="组合数")
        ax.legend(frameon=False)
        tidy(ax, key != "sharpe")
    draw(fig, destination, "parameter_distributions")

    slice_ = grid.loc[(grid["growth_all"] == base.growth_all) & (grid["dividend_all"] == base.dividend_all)
                      & (grid["growth_recent"] == base.growth_recent) & (grid["dividend_recent"] == base.dividend_recent)
                      & (grid["tilt"] == base.tilt)]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.7), layout="constrained")
    for ax, key in zip(axes, MEASURES):
        matrix = slice_.pivot(index="window", columns="confirmation_days", values=key)
        image = ax.imshow(matrix.to_numpy(), aspect="auto", cmap="viridis")
        ax.set(title=UNITS[key], xlabel="连续确认天数", ylabel="近期窗口（交易日）",
               xticks=np.arange(len(matrix.columns)), xticklabels=matrix.columns,
               yticks=np.arange(len(matrix.index)), yticklabels=matrix.index)
        start, top = image.get_clim()
        for (i, j), value in np.ndenumerate(matrix.to_numpy()):
            ink = "#101828" if value > start + .72 * (top - start) else "white"
            ax.text(j, i, f"{value:.1%}" if key != "sharpe" else f"{value:.2f}", ha="center",
                    va="center", fontsize=9, color=ink)
        rectangle = plt.Rectangle(
            (matrix.columns.get_loc(base.confirmation_days) - .5, matrix.index.get_loc(base.window) - .5),
            1, 1, fill=False, edgecolor="#e37d35", linewidth=2.7,
        )
        ax.add_patch(rectangle)
    draw(fig, destination, "parameter_heatmaps")


def random_plot(draws, stats, destination):
    fig, axes = plt.subplots(2, 3, figsize=(13.5, 7.1), layout="constrained")
    for i, (strategy, label) in enumerate((("rotation_75", "75/25"), ("rotation_100", "100%"))):
        used = draws.loc[draws["strategy"].eq(strategy)]
        for j, measure in enumerate(MEASURES):
            ax = axes[i, j]
            bounds = np.histogram_bin_edges(used[measure], bins=45)
            for color, (family, title) in zip((COLORS[0], COLORS[1]), (("switch_dates", "随机日期"), ("holding_stages", "随机阶段"))):
                xs = used.loc[used["family"].eq(family), measure]
                ax.hist(xs, bins=bounds, histtype="step", density=True, linewidth=1.45, color=color, label=title)
            ref = stats.loc[stats["strategy"].eq(strategy) & stats["metric"].eq(measure), "original"].iloc[0]
            ax.axvline(ref, color=COLORS[2], linewidth=2, label="原策略")
            ax.set(title=f"{label}　{UNITS[measure]}", ylabel="概率密度（条件对照）")
            tidy(ax, measure != "sharpe")
            if j == 0:
                ax.legend(frameon=False, fontsize=8)
    draw(fig, destination, "random_distributions")


def stress_plot(paths, destination):
    groups = [
        ("历史路径与成交延迟", {"baseline": "基准", "delay_5": "延迟 5 日", "delay_20": "延迟 20 日", "cost_50bps": "每边 50 bp"}),
        ("构造的价格与数据冲击", {"baseline": "基准", "target_drop_30%": "目标下跌 30%", "both_drop_20%": "双资产下跌 20%", "persistent_ratio_x1.35": "比值偏高 35%"}),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 8), layout="constrained", sharex=True)
    for i, (name, label) in enumerate((("rotation_75", "75/25"), ("rotation_100", "100%"))):
        for j, (title, subset) in enumerate(groups):
            ax = axes[i, j]
            for color, (key, desc) in zip(COLORS, subset.items()):
                rows = paths.loc[paths["strategy"].eq(name) & paths["scenario"].eq(key)]
                ax.plot(rows["date"], rows["nav"] / 100_000, color=color, linewidth=1.15, label=desc)
            ax.set(title=f"{label}　{title}", ylabel="初始本金倍数")
            ax.legend(frameon=False, fontsize=8)
            tidy(ax)
    draw(fig, destination, "stress_paths")
