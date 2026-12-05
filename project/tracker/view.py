"""Chinese dashboard pages. Strategy and accounting stay outside the UI."""

from datetime import datetime

import pandas as pd
import streamlit as st

from src.config import EXECUTION, INDEX_CODES
from stage2.analysis import metrics

from . import charts
from .config import MAX_NEW_CLOSE_MOVE, SHANGHAI, SOURCE_NAMES, STATE_LABELS, STRATEGY_NAMES
from .research import comparison, period_slice
from .update import update


LOG_STATUS = {"updated": "已更新", "unchanged": "无需更新", "error": "更新失败", "busy": "更新进行中"}


def fmt(value, pattern=".2%"):
    return "—" if pd.isna(value) else format(value, pattern)


def day_text(value, fallback="—"):
    return fallback if pd.isna(value) else pd.Timestamp(value).strftime("%Y-%m-%d")


def timestamp_text(value):
    if not value:
        return "更新时间未记录"
    return datetime.fromisoformat(value).astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M:%S 北京时间")


def plot(figure, key):
    st.plotly_chart(figure, key=key, width="stretch", config={"displaylogo": False, "scrollZoom": False})


def select_period(dates, key):
    low, high = dates.min().date(), dates.max().date()
    selected = st.date_input(
        "起始日期和结束日期", value=(low, high), min_value=low, max_value=high,
        format="YYYY-MM-DD", key=key,
    )
    if len(selected) != 2:
        st.info("请选择完整的日期区间。")
        return None
    return selected


def overview(result, snapshot, logs):
    state = result.state
    st.title("策略总览")
    st.markdown(
        f'<div class="research-hero"><p><strong>75/25 动态分位数轮动</strong>　|　'
        f'已校验至 {day_text(state["date"])} 收盘</p></div>',
        unsafe_allow_html=True,
    )
    cols = st.columns(3)
    cols[0].metric("创业板／红利低波比值", fmt(state["ratio"], ".4f"))
    cols[1].metric("全历史分位数", fmt(state["all"]))
    cols[2].metric("近期 1250 日分位数", fmt(state["recent"]))
    st.subheader("收盘点位与信号")
    cols = st.columns(3)
    cols[0].markdown("**创业板指 · 399006**")
    cols[0].write(fmt(state["growth_close"], ",.2f"))
    cols[1].markdown("**红利低波 · H30269**")
    cols[1].write(fmt(state["dividend_close"], ",.2f"))
    cols[2].markdown("**当前候选状态**")
    cols[2].write(f"{STATE_LABELS[state['candidate']]} · 连续 {state['streak']} 日")
    if state["signal"] != "none":
        confirmation = f"当日目标变化 · {STATE_LABELS[state['signal']]}"
    elif state["confirmed"]:
        confirmation = "连续确认条件已满足，当日目标维持"
    else:
        confirmation = "当日未达到连续确认条件"
    st.caption(confirmation)

    st.subheader("75/25 模拟组合状态")
    target, actual = st.columns(2)
    for column, title, weights in [
        (target, "最近目标仓位", state["target_weights"]),
        (actual, "收盘实际模拟持仓", state["actual_weights"]),
    ]:
        with column:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                st.write(f"159915　{weights[0]:.2%}　　512890　{weights[1]:.2%}　　现金　{weights[2]:.2%}")
    st.caption(f"最近一次模拟调仓 {day_text(state['last_rebalance'])}　·　最近模拟成交 {day_text(state['last_execution'])}")
    if state["pending"]:
        st.info(f"有已确认的模拟目标等待成交。下一已知日历日期 {day_text(state['pending_date'], '待日历确认')}，成交以校验后的开盘行情为准。")
    st.subheader("历史模拟净值")
    plot(charts.value_curve(result.portfolios["rotation_75"][0]), "overview_nav")


def history(result, snapshot, logs):
    st.title("历史指标")
    st.caption("指数收盘点位生成信号。分位数的参考样本严格早于比较日。")
    dates = select_period(result.indicators["date"], "history_interval")
    if not dates:
        return
    rows = period_slice(result.indicators, *dates)
    if rows.empty:
        st.info("此区间没有交易日。")
        return
    st.subheader("指数收盘走势")
    plot(charts.index_levels(rows), "index_levels")
    st.subheader("指数比值与目标信号")
    plot(charts.ratio_curve(rows, result.schedule), "ratio")
    st.subheader("双窗口分位数与阈值")
    plot(charts.percentiles(rows, result.schedule), "percentiles")


def portfolio(result, snapshot, logs):
    st.title("模拟组合")
    st.caption(f"75/25 动态轮动 · 初始资金 {EXECUTION.initial_capital:,.0f} 元 · 单边模拟成本 {EXECUTION.cost_rate * 10_000:.0f} bp")
    daily, trades = result.portfolios["rotation_75"]
    stats = metrics(daily)
    cols = st.columns(3)
    cols[0].metric("累计收益", fmt(stats["total_return"]))
    cols[1].metric("历史最大回撤", fmt(stats["max_drawdown"]))
    cols[2].metric("累计交易成本（元）", fmt(stats["transaction_cost"], ",.2f"))
    st.subheader("模拟净值")
    plot(charts.value_curve(daily), "portfolio_nav")
    st.subheader("两只 ETF 与现金的收盘比例")
    plot(charts.weights_curve(daily), "weights")
    st.subheader("历史模拟成交")
    if trades.empty:
        st.info("当前快照内没有发生模拟成交。")
        return
    details = pd.DataFrame({
        "信号日期": trades["signal_date"].map(day_text),
        "模拟成交日期": trades["date"].map(day_text),
        "目标方向": trades["reason"].map(STATE_LABELS),
        "159915 目标": trades["target_growth"].map(fmt),
        "512890 目标": trades["target_dividend"].map(fmt),
        "买入额（元）": trades["buy_notional"].map(lambda x: fmt(x, ",.2f")),
        "卖出额（元）": trades["sell_notional"].map(lambda x: fmt(x, ",.2f")),
        "成本（元）": trades["cost"].map(lambda x: fmt(x, ",.2f")),
    })
    st.dataframe(details.iloc[::-1], hide_index=True, width="stretch")


def compare(result, snapshot, logs):
    st.title("策略对照")
    st.caption("切换区间时沿用原有持仓路径。每条净值曲线以所选首个交易日前收盘为 1。")
    dates = select_period(result.portfolios["rotation_75"][0]["date"], "compare_interval")
    if not dates:
        return
    windows, summary = comparison(result.portfolios, *dates)
    if not windows:
        st.info("此区间没有交易日。")
        return
    st.subheader("区间净值")
    plot(charts.comparisons(windows), "compare_nav")
    st.subheader("区间回撤")
    plot(charts.comparisons(windows, drawdown=True), "compare_dd")
    st.subheader("区间绩效")
    rows = []
    for key, label in STRATEGY_NAMES.items():
        record = summary[key]
        rows.append({
            "策略": label, "累计收益": fmt(record["total_return"]), "年化收益": fmt(record["cagr"]),
            "最大回撤": fmt(record["max_drawdown"]), "年化波动": fmt(record["annual_volatility"]),
            "夏普": fmt(record["sharpe"], ".2f"), "年化双边换手": fmt(record["annual_turnover"]),
            "调仓次数": record["rebalances"], "成本（元）": fmt(record["transaction_cost"], ",.2f"),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def data_management(result, snapshot, logs):
    st.title("数据管理")
    cols = st.columns([2, 1])
    cols[0].write(f"**有效行情截至 {snapshot.end_date}**")
    cols[0].caption(f"快照更新时间 · {timestamp_text(snapshot.updated_at)}")
    with cols[1]:
        if st.button("手动更新数据", key="refresh_data", type="primary"):
            try:
                with st.spinner("正在获取公开行情并校验新增交易日…"):
                    update()
            except OSError as error:
                st.error(f"无法写入运行目录 · {error}")
            else:
                st.rerun()
    if logs:
        latest = logs[0]
        message = f"{LOG_STATUS[latest['status']]} · {latest['message']}"
        if latest["status"] == "error":
            st.error(message)
        elif latest["status"] == "updated":
            st.success(message)
        else:
            st.info(message)
        st.caption(f"最近检查 · {timestamp_text(latest['finished_at'])}")

    st.subheader("数据来源与覆盖")
    rows = []
    for code in INDEX_CODES.values():
        info = result.index_audit["index_sources"][code]
        rows.append({"标的": code, "源文件起始": info["first"], "源文件结束": info["last"],
                     "源记录数": info["rows"], "来源": SOURCE_NAMES[code]})
    for code, info in result.etf_audit.items():
        rows.append({"标的": code, "源文件起始": info["raw_first"], "源文件结束": info["raw_last"],
                     "源记录数": info["raw_sina_rows"], "来源": SOURCE_NAMES[code]})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"交易日历 · {SOURCE_NAMES['交易日历']}　　公司行动 · {SOURCE_NAMES['基金公司行动']}")

    st.subheader("数据完整性")
    index_check = result.index_audit
    etf_sessions = next(iter(result.etf_audit.values()))["aligned_rows"]
    st.success(f"已核对交易日期、重复值、缺失值、有效收盘价和 ETF 开高低收。共同指数交易日 {index_check['shared_rows']:,} 个，ETF 估值日 {etf_sessions:,} 个。")
    st.caption(f"新日线的指数或复权 ETF 单日收盘变动超过 {MAX_NEW_CLOSE_MOVE:.0%} 时暂停发布，等待核验。")
    with st.expander("已知异常变动与停牌记录"):
        for code, info in result.etf_audit.items():
            st.write(f"{code} 已核实停牌 · {', '.join(info['verified_suspensions']) or '无'}")
        for name, moves in {**index_check["index_large_daily_moves"], **{
            code: info["adjusted_large_daily_moves"] for code, info in result.etf_audit.items()
        }}.items():
            if moves:
                st.write(f"{name} · " + "，".join(f"{date} {move:+.2%}" for date, move in moves.items()))

    st.subheader("更新日志")
    if logs:
        st.dataframe(pd.DataFrame([{
            "结束时间（北京）": timestamp_text(record["finished_at"]), "状态": LOG_STATUS[record["status"]],
            "生效行情日期": record.get("data_date", "—"), "说明": record["message"],
        } for record in logs]), hide_index=True, width="stretch")
    else:
        st.info("当前使用研究快照，尚无更新记录。")


PAGES = {"策略总览": overview, "历史指标": history, "模拟组合": portfolio, "策略对照": compare, "数据管理": data_management}
