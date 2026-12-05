"""Chinese figures for the principal and stress relationships."""

import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter, ScalarFormatter

from stage4.charts import font

from .config import ROTATIONS, STRATEGIES


COLORS = {0: "#364f79", 1: "#078075", 5: "#b55339"}
METHOD = {"down": "向下取整", "min_error": "最小偏差"}
MEASURES = (
    ("cagr", "复合年化收益率"),
    ("max_drawdown", "最大回撤"),
    ("transaction_cost_rate_on_initial", "累计佣金与滑点 / 初始本金"),
    ("mean_utilization", "首次目标日起平均资金利用率"),
    ("mean_target_error", "调仓日平均目标仓位误差"),
    ("annualized_gap_to_ideal", "相对理想模型的年化收益差"),
)


def axis_labels(ax, percent=True):
    ax.set_xscale("log")
    ax.set_xticks([1000, 2000, 5000, 10000, 30000, 100000])
    ax.xaxis.set_major_formatter(ScalarFormatter())
    ax.set_xlabel("初始本金（元，对数轴）")
    if percent:
        ax.yaxis.set_major_formatter(PercentFormatter(1.))
    ax.grid(axis="y", alpha=.23)
    ax.spines[["top", "right"]].set_visible(False)


def make_charts(output, main, stress, frequency):
    font()
    charts = output / "charts"
    charts.mkdir(exist_ok=True)
    for strategy in ROTATIONS:
        subset = main.query("strategy == @strategy and commission_bps == 3 and rounding != 'fractional'")
        fig, axes = plt.subplots(2, 3, figsize=(15.5, 8.6), layout="constrained")
        fig.suptitle(f"{STRATEGIES[strategy]}的本金敏感性　｜　比例佣金 3 bp，滑点 2 bp", fontsize=17)
        for ax, (measure, label) in zip(axes.flat, MEASURES):
            for (minimum, rounding), data in subset.groupby(["minimum", "rounding"]):
                ordered = data.sort_values("initial_capital")
                ax.plot(ordered.initial_capital, ordered[measure], color=COLORS[minimum],
                        linestyle="-" if rounding == "min_error" else "--", marker=".", linewidth=1.45,
                        label=f"最低 {minimum:g} 元 · {METHOD[rounding]}")
            ax.set_title(label)
            axis_labels(ax)
            if measure == "annualized_gap_to_ideal":
                ax.axhline(0, color="#72767c", lw=.8)
        axes[0, 1].legend(fontsize=8.5, ncols=2, frameon=False, loc="best")
        fig.savefig(charts / f"{strategy}_capital.png", dpi=150, facecolor="white")
        plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.6), layout="constrained")
    fig.suptitle("压力情景　｜　75/25 轮动的最小偏差取整", fontsize=16)
    scaled = stress.query("strategy == 'rotation_75' and rounding == 'min_error' and scenario == 'price_level'")
    for scale, piece in scaled.groupby("price_scale"):
        axes[0].plot(piece.initial_capital, piece.missing_dual_targets, marker=".", label=f"价格 × {scale:g}")
    axes[0].set_title("无法同时持有两只 ETF 的目标次数")
    axes[0].legend(fontsize=9, ncols=2, frameon=False)
    axis_labels(axes[0], percent=False)
    shock = stress.query("strategy == 'rotation_75' and rounding == 'min_error' and scenario == 'fee_shock'")
    base = main.query("strategy == 'rotation_75' and rounding == 'min_error' and commission_bps == 3 and minimum == 1")
    for piece, label in ((base, "费用全期固定"), (shock, "2024-01-10 提高费用")):
        axes[1].plot(piece.initial_capital, piece.cagr, marker=".", label=label)
    axes[1].set_title("费用突升后的年化收益率")
    axes[1].legend(fontsize=9, frameon=False)
    axis_labels(axes[1])
    selected = frequency.query("strategy == 'rotation_75' and rounding == 'min_error' and minimum == 5")
    for n, piece in selected.groupby("assumed_switches_per_year"):
        axes[2].plot(piece.initial_capital, piece.annual_floor_uplift_on_initial, marker=".", label=f"每年 {n} 次")
    axes[2].set_title("假设切换频率下的年度最低佣金增量")
    axes[2].legend(fontsize=9, frameon=False)
    axis_labels(axes[2])
    fig.savefig(charts / "stress.png", dpi=150, facecolor="white")
    plt.close(fig)
