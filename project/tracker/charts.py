"""Presentation for research series already computed by the core modules."""

from html import escape

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.config import STRATEGY

from .config import STRATEGY_NAMES


NAV_COLORS = {
    "rotation_75": "#087e77", "rotation_100": "#28487b", "equal_hold": "#76629e",
    "growth_hold": "#b86131", "dividend_hold": "#6b788a",
}
GROWTH = "#2168b4"
DIVIDEND = "#087e77"
CANDIDATE_COLORS = {"growth": "#2168b4", "dividend": "#b86131"}


def layout(fig, ylabel=None, *, height=335):
    fig.update_layout(
        height=height, paper_bgcolor="white", plot_bgcolor="white",
        font=dict(family="Microsoft YaHei UI, PingFang SC, sans-serif", size=13, color="#273e53"),
        margin=dict(t=32, l=12, b=35, r=18), hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.025, x=0),
    )
    fig.update_yaxes(title_text=ylabel, gridcolor="#e6edf2", zerolinecolor="#d8e1ea")
    fig.update_xaxes(showgrid=False, linecolor="#d8e1ea", tickformat="%Y-%m", hoverformat="%Y-%m-%d")
    return fig


def line(name, dates, values, color, *, value_format=".2f", width=1.8):
    return go.Scatter(
        name=name, x=dates, y=values, mode="lines", line={"color": color, "width": width},
        hovertemplate=f"%{{y:{value_format}}}<extra>{escape(name)}</extra>",
    )


def index_levels(rows):
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12)
    fig.add_trace(line("创业板指 399006", rows["date"], rows["close_growth"], GROWTH), row=1, col=1)
    fig.add_trace(line("红利低波 H30269", rows["date"], rows["close_dividend"], DIVIDEND), row=2, col=1)
    layout(fig, height=425)
    fig.update_yaxes(title_text="创业板点位", row=1, col=1)
    fig.update_yaxes(title_text="红利低波点位", row=2, col=1)
    return fig


def ratio_curve(rows, schedule):
    fig = go.Figure(line("指数比值", rows["date"], rows["ratio"], "#28487b", value_format=".4f"))
    ratios = rows.set_index("date")["ratio"]
    for direction, name in (("growth", "成长目标信号"), ("dividend", "红利目标信号")):
        selected = schedule.loc[schedule["signal"].eq(direction) & schedule["date"].isin(ratios.index), "date"]
        fig.add_trace(go.Scatter(
            x=selected, y=ratios.reindex(selected), name=name, mode="markers",
            marker=dict(size=10, symbol="diamond", color=CANDIDATE_COLORS[direction], line=dict(color="white", width=1)),
            hovertemplate=f"%{{y:.4f}}<extra>{name}</extra>",
        ))
    return layout(fig, "399006 ÷ H30269")


def percentiles(rows, schedule):
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.13)
    for i, (column, name, low, high) in enumerate([
        ("percentile_all", "全历史分位", STRATEGY.growth_all, STRATEGY.dividend_all),
        ("percentile_5y", "近期分位", STRATEGY.growth_recent, STRATEGY.dividend_recent),
    ], 1):
        fig.add_trace(line(name, rows["date"], rows[column], "#28487b", value_format=".2%"), row=i, col=1)
        for threshold, color in ((low, GROWTH), (high, "#b86131")):
            fig.add_hline(
                y=threshold, line=dict(dash="dot", color=color, width=1.25), row=i, col=1,
                annotation_text=f"{threshold:.0%}", annotation_position="bottom right" if threshold < .5 else "top right",
                annotation_font_color=color,
            )
        values = rows.set_index("date")[column]
        for direction, label in (("growth", "成长目标信号"), ("dividend", "红利目标信号")):
            dates = schedule.loc[schedule["signal"].eq(direction) & schedule["date"].isin(values.index), "date"]
            fig.add_trace(go.Scatter(
                x=dates, y=values.reindex(dates), mode="markers", name=label, showlegend=(i == 1),
                marker=dict(size=8, color=CANDIDATE_COLORS[direction], symbol="diamond"),
                hovertemplate=f"%{{y:.2%}}<extra>{label}</extra>",
            ), row=i, col=1)
        fig.update_yaxes(tickformat=".0%", range=[-.04, 1.04], title_text=name, row=i, col=1)
    return layout(fig, height=465)


def value_curve(daily):
    fig = go.Figure(line("75/25 模拟净值", daily["date"], daily["nav"], NAV_COLORS["rotation_75"],
                         value_format=",.2f", width=2.4))
    fig.update_yaxes(tickformat=",.0f")
    return layout(fig, "模拟净值（元）")


def weights_curve(daily):
    fig = go.Figure()
    for column, label, color in [
        ("growth_weight", "159915 创业板", "#3276b5"),
        ("dividend_weight", "512890 红利低波", "#43a497"),
        ("cash_weight", "现金", "#a5afbe"),
    ]:
        fig.add_trace(go.Scatter(
            x=daily["date"], y=daily[column], name=label, mode="lines", stackgroup="allocation",
            line=dict(color=color, width=1), hovertemplate=f"%{{y:.2%}}<extra>{label}</extra>",
        ))
    fig.update_yaxes(range=[0, 1], tickformat=".0%")
    return layout(fig, "收盘实际仓位")


def comparisons(windows, *, drawdown=False):
    fig = go.Figure()
    field = "drawdown" if drawdown else "relative_nav"
    for key, name in STRATEGY_NAMES.items():
        if key in windows:
            df = windows[key]
            fig.add_trace(line(name, df["date"], df[field], NAV_COLORS[key], value_format=".2%" if drawdown else ".3f",
                               width=2.4 if key == "rotation_75" else 1.65))
    fig.update_yaxes(tickformat=".0%" if drawdown else ".2f")
    return layout(fig, "区间回撤" if drawdown else "区间起点前净值 = 1", height=370)
