"""Write a portable Chinese Markdown report from the completed study."""

import numpy as np
import pandas as pd


REPORT_NAME = "第二阶段研究报告.md"
LABELS = {
    "growth_hold": "159915 买入持有",
    "dividend_hold": "512890 买入持有",
    "equal_hold": "50/50 静态",
    "rotation_100": "100% 轮动",
    "rotation_75": "75/25 轮动",
}
STATES = {"cash": "现金等待", "growth": "偏创业板", "dividend": "偏红利低波"}
SENSITIVITY_LABELS = {
    "baseline": "基准",
    "window_1000": "近期窗口 1000 日",
    "window_1500": "近期窗口 1500 日",
    "confirm_3": "确认 3 日",
    "confirm_7": "确认 7 日",
    "narrow": "收紧阈值",
    "wide": "放宽阈值",
    "includes_today": "窗口纳入当天",
    "zero_cost": "单边 0 bp",
    "double_cost": "单边 10 bp",
    "initial_50_50": "上市日起用 50/50 启动",
}
PERIOD_LABELS = {
    "pre_holdout": "2019-01-18 至 2022-12-30",
    "holdout": "2023-01-03 至 2026-12-01",
    "2023_2024": "2023-01-03 至 2024-12-31",
    "2025_end": "2025 年首日至 2026-12-01",
}


def pct(value):
    return f"{value:.2%}".replace("-", "−")


def number(value):
    return f"{value:,.2f}" if np.isfinite(value) else "未定义"


def day(value):
    return value.strftime("%Y-%m-%d") if pd.notna(value) else "—"


def table(header, rows):
    return "\n".join(
        ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
        + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    )


def chart(file, alt):
    return f"![{alt}](charts/{file}.png)"


def comparisons(stats, annual):
    full = stats.loc[stats["period"].eq("full")]
    returns = table(
        ["实验", "累计收益", "CAGR", "MDD", "年化波动", "夏普", "卡玛", "最长回撤日数"],
        [[LABELS[x.strategy], pct(x.total_return), pct(x.cagr), pct(x.max_drawdown),
          pct(x.annual_volatility), number(x.sharpe), number(x.calmar), x.max_drawdown_duration_sessions]
         for x in full.itertuples(index=False)],
    )
    costs = table(
        ["实验", "期末净值（元）", "年化双边换手", "成交事件", "调仓次数", "累计费用（元）"],
        [[LABELS[x.strategy], number(x.ending_nav), pct(x.annual_turnover), x.executions, x.rebalances, number(x.transaction_cost)]
         for x in full.itertuples(index=False)],
    )
    pivot = annual.pivot(index="year", columns="strategy", values="total_return")
    yearly = table(
        ["年度", *LABELS.values()],
        [[f"{y}*" if y in (pivot.index[0], pivot.index[-1]) else y,
          *[pct(row[key]) for key in LABELS]] for y, row in pivot.iterrows()],
    )
    return "\n\n".join([
        "## 五组实验的绩效",
        returns, costs, chart("nav", "五组实验累计净值"),
        chart("drawdown", "五组实验历史回撤"),
        "### 逐年收益", "带星号的 2019 和 2026 年仅覆盖样本中的部分交易日。",
        yearly, chart("annual_returns", "各实验逐年累计收益"),
    ])


def reliability(stats, stages, starting, omitted, sensitivity, experiments):
    by_segment = stats.pivot(index="period", columns="strategy", values="cagr")
    segments = table(
        ["时间区间", *LABELS.values()],
        [[label, *[pct(by_segment.at[key, strategy]) for strategy in LABELS]]
         for key, label in PERIOD_LABELS.items()],
    )
    openings = []
    for (scenario, when), group in starting.groupby(["scenario", "requested_start"], sort=False):
        p = group.set_index("strategy")
        openings.append([
            "同步入场" if scenario == "synchronized_first_execution" else "重启",
            day(when), day(p.at["rotation_75", "first_execution"]),
            p.at["rotation_75", "cash_wait_sessions"],
            pct(p.at["equal_hold", "cagr"]), pct(p.at["rotation_100", "cagr"]), pct(p.at["rotation_75", "cagr"]),
        ])
    start_table = table(
        ["口径", "要求起始日", "75/25 首次成交", "现金等待日", "50/50 CAGR", "100% CAGR", "75/25 CAGR"],
        openings,
    )
    contribution = table(
        ["实验", "仓位状态", "起点 → 终点", "阶段收益", "阶段损益（元）", "占全期净增值"],
        [[LABELS[x.strategy], STATES[x.state], f"{day(x.entry_date)} → {day(x.exit_date)}",
          pct(x.stage_return), number(x.profit_cny), pct(x.share_of_total_profit)]
         for x in stages.itertuples(index=False)],
    )
    maximum = stages.loc[stages.groupby("strategy")["profit_cny"].idxmax()].set_index("strategy")
    skipped = omitted.pivot(index="omitted_execution", columns="strategy", values="delta_cagr")
    skipped_table = table(
        ["略过的原模拟成交日", "100% CAGR 变化（百分点）", "75/25 CAGR 变化（百分点）"],
        [[day(d), f"{r.rotation_100 * 100:+.2f}", f"{r.rotation_75 * 100:+.2f}"] for d, r in skipped.iterrows()],
    )
    parameter_index = sensitivity.set_index(["scenario", "period", "strategy"])
    param_table = table(
        ["单项变化", "100% 全期", "75/25 全期", "100% 留出段", "75/25 留出段"],
        [[label, *[pct(parameter_index.at[(key, period, strategy), "cagr"])
                   for period in ("full", "holdout") for strategy in ("rotation_100", "rotation_75")]]
         for key, label in SENSITIVITY_LABELS.items()],
    )
    paired = starting.loc[starting["scenario"].eq("synchronized_first_execution")].set_index("strategy")
    baseline_wait = int(experiments["rotation_75"][0]["cash_weight"].eq(1).sum())
    full75 = stats.loc[stats["strategy"].eq("rotation_75") & stats["period"].eq("full"), "cagr"].iloc[0]
    cold75 = starting.loc[starting["scenario"].eq("fresh_start") & starting["strategy"].eq("rotation_75"), "cagr"]
    full75_changes = sensitivity.loc[
        sensitivity["strategy"].eq("rotation_75") & sensitivity["period"].eq("full"), "cagr"
    ]
    best_span = maximum.at["rotation_75", "share_of_total_profit"]
    far = omitted.loc[omitted["strategy"].eq("rotation_75")].sort_values("delta_cagr").iloc[0]
    return "\n\n".join([
        "## 可靠性与敏感性",
        "### 初始现金与日期敏感性",
        f"主对照从同一 ETF 样本首日开始。持有组立即入场，两组轮动先等待 {baseline_wait} 个交易日。"
        "因此主对照把现金等待也视为策略的一部分。同步入场面板改从第一笔轮动成交日开始，"
        "所有策略在同一开盘用相同本金建仓，轮动沿用前一交易日已确认的目标。",
        f"同步后，75/25 的 CAGR 为 {pct(paired.at['rotation_75', 'cagr'])}，"
        f"主对照为 {pct(full75)}，同期的 50/50 静态为 {pct(paired.at['equal_hold', 'cagr'])}。"
        f"预设日期重启后，75/25 的 CAGR 范围为 {pct(cold75.min())}–{pct(cold75.max())}。"
        "重启保留当时已经发生的指数排名和连续候选历史，仓位与挂单清空，重新从当天收盘确认。"
        "终点固定，差异同时反映入场路径和样本长度，尤其是较晚锚点。",
        start_table,
        "### 不同时段",
        segments,
        "表中为年化收益。各分段从前一个收盘净值起算，继承当时持仓。"
        "2023 至 2024 与 2025 至样本末互不重叠，整体留出段包含这两段。"
        "2023 年界点是已知完整样本后选定的历史切片，仍有相同资产和阈值背景。"
        "留出段的模拟只有两次目标切换，日度收益存在序列相关与共同市场暴露。"
        "这些结果支持描述特定历史区段的表现，无法确立统计显著性或独立样本外有效性。",
        "### 持仓阶段和略过事件",
        contribution,
        f"75/25 最大贡献阶段占全期净增值 {pct(best_span)}。"
        f"略过 {day(far.omitted_execution)} 的成交时，75/25 的 CAGR 变化为 "
        f"{far.delta_cagr * 100:+.2f} 个百分点。"
        "略过实验每次拿掉一项原定目标更新，保存其余原定日期与方向，并跳过因此变成连续同方向的目标。"
        "这是事后反事实压力测试，反映对少数关键切换的依赖，不能视为新信号规则的验证。",
        skipped_table, chart("stage_contributions", "持仓阶段的净值增减贡献"),
        "阶段边界用下一次成交前的开盘净值。隔夜涨跌归旧阶段，交易成本归新阶段。"
        "表内阶段损益可以直接相加，阶段增长因子则相乘。重仓阶段的长期行情与事件时点都会影响贡献。",
        "### 单项参数改动",
        param_table,
        f"75/25 的全期 CAGR 在上述情景中为 {pct(full75_changes.min())}–{pct(full75_changes.max())}。"
        "收紧时，全历史阈值为 8%／92%，近期为 12%／88%。放宽时分别为 12%／88% 和 18%／82%。"
        "成本档是买卖每边合计 0、5 或 10 个基点。初始 50/50 仅检验未知的启动规则。"
        "逐次只改一个参数组或一项假设，所有情景按原先设定的顺序报告。",
    ])


def write_report(destination, stats, annual, stages, starts, omitted, parameters, audit, experiments):
    full = stats.loc[stats["period"].eq("full")].set_index("strategy")
    base, tilted = full.loc["rotation_100"], full.loc["rotation_75"]
    tilted_holdout = stats.loc[stats["period"].eq("holdout") & stats["strategy"].eq("rotation_75")].iloc[0]
    action = audit["corporate_actions_held"][0]
    fills = experiments["rotation_75"][1]
    entries = table(
        ["信号收盘日", "模拟成交开盘日", "目标创业板", "目标红利低波", "买卖合计费用（元）"],
        [[day(x.signal_date), day(x.date), pct(x.target_growth), pct(x.target_dividend), number(x.cost)]
         for x in fills.itertuples(index=False)],
    )
    link_lines = "\n".join(
        f"- {label} · [逐日账本](strategies/{key}/daily.csv) · [逐笔记录](strategies/{key}/trades.csv)"
        for key, label in LABELS.items()
    )
    text = f"""# 第二阶段 · 创业板与红利低波轮动研究

指数研究样本为 2014-01-02 至 2026-12-01，ETF 主对照为 {base.start} 至 {base.end}。本报告只讨论历史模拟。

75/25 目标仓位实验的全期 CAGR 为 **{pct(tilted.cagr)}**，最大回撤为 **{pct(tilted.max_drawdown)}**，共 {tilted.executions} 笔成交。第一阶段的 100% 轮动经独立复算，期末净值 **{number(audit['ending_nav'])} 元**，CAGR **{pct(audit['cagr'])}**，最大回撤 **{pct(audit['max_drawdown'])}**。75/25 留出段 CAGR 为 {pct(tilted_holdout.cagr)}，样本只有 {tilted_holdout.executions} 笔调仓事件。

## 已核实的规则和实验选择

公开网页列出 399006 收盘点位除以 H30269 收盘点位、逐日扩张历史分位数、1250 个交易日近期窗口、连续 5 日确认及每自然月最多调仓一次。成长相对低位须同时达到全历史 ≤10% 与近期 ≤15%，红利相对低位须同时达到全历史 ≥90% 与近期 ≥85%。展示的 159915／512890 目标为 75%／25%、25%／75%，中性显示维持。 [策略分享页](https://growth-value-rotation-13286.app.workbuddy.host/?sharecode=LWRNUZEH3X)

第二阶段重新下载的网页 HTML 与第一阶段存档字节一致。其内置快照截至 2026-12-03，近期数组末值等于快照最新比值。快照包含 30 段图表色带，其中 2019-01-18 起有 14 段。页面把每段的起止日期和方向用于绘图，本文四个信号日全部与对应方向的色带起点一致。同一方向可以有多个色带，部分始于 ETF 可回测区间之前。前端实时状态直接判断两个分位数，盘中比值还通过 ETF 行情估算红利指数。页面的数据接口请求超时，本次来源核实以公开网页内置快照和前端可见逻辑为依据。 [策略分享页](https://growth-value-rotation-13286.app.workbuddy.host/?sharecode=LWRNUZEH3X)

原作者的初始资金配置、实际成交时点、仓位在中性期的再平衡阈值和日内或分批执行细节仍待核实。本研究采用下列统一实验约定。

- 两组轮动在第一笔成交前持有现金。100% 实验逐次持有方向对应的单只 ETF，75/25 实验在目标切换开盘把两只 ETF 调到 75%／25% 或 25%／75%。中性和重复方向维持份额，实际权重随价格自然漂移。组合实际权重是收盘市值占比。
- 三个持有组在 ETF 样本第一可交易日开盘建仓。50/50 只指初始等权，此后持有两只 ETF 份额、允许权重漂移，无定期再平衡。
- 分位数用当天收盘值对比此前有效样本，经验分布计入小于或等于当天比值的历史观测。早期需积满 1250 个交易日。纳入当天另作敏感性情景。
- 对轮动，确认日收盘到成交日开盘承担原持仓的价格波动。下一个两只 ETF 都可交易的开盘执行，信号月和成交月各最多一次。保留小数份额，默认零现金利率、不模拟最低佣金与限价排队。成交额每边收 3 bp 佣金和 2 bp 滑点，期末按收盘估值。1 bp 等于 0.01%。
- 调目标时按现有仓位计算净买卖差额。令开盘交易前净值为 `V`，成交后净值为 `X`，原各 ETF 市值为 `vᵢ`，目标权重为 `wᵢ`，每边费率为 `f`。用 `X + f × Σ|wᵢX − vᵢ| = V` 求出 `X`，再以 `wᵢX` 为每只 ETF 的目标市值。这样两边费用同时扣除，成交后按计费后的净值满足目标。

{entries}

{chart("weights", "75/25 实际收盘权重和最近一次目标")}

{chart("ratio_and_signals", "比值、分位数、确认日和成交日")}

## 数据与第一阶段独立审计

指数来自现有 AKShare 数据快照，创业板指数取新浪日线，红利低波指数取中证指数历史行情。ETF 使用 AKShare 新浪未复权场内价。复查交易日历、原始与补充快照哈希、重复日期、正价格和开高低收约束。H30269 的休市记录按日历去除，最终审计 {audit['index_sessions_recomputed']} 个共同指数日、{audit['etf_sessions_reconciled']} 个 ETF 估值日。159915 有四笔新浪零成交量记录用与其开高低收一致的腾讯数据校验和补充。 [AKShare 新浪 ETF 日线](https://github.com/akfamily/akshare/blob/main/akshare/fund/fund_etf_sina.py)

- **排名与时钟**　独立用原始指数日期和收盘价重算分位数、候选方向、连续确认与下一可交易日。选择 {len(audit['prefix_and_future_shock_cutoffs'])} 个信号、停牌附近的截点，分别截尾重跑和故意改变未来日期的指数比值及 ETF 价格。截点及此前的候选、信号与净值一致。已知交易日历和已公告停牌日用于预约开盘，参与信号计算的价格均截至当日收盘。
- **拆分、分红与停牌**　512890 于 2021-10-22 按 1:2 拆分并停牌，2021-10-25 恢复交易，独立原始份额法在复牌首笔报价前将持有份额乘以 {action['shares_multiplier']:.0f}。该复牌日原始收盘为 {action['raw_close']:.3f} 元，停牌前为 {action['prior_raw_close']:.3f} 元，按份额还原的经济收益为 {pct(action['economic_close_return'])}。159915 的 2021-02-08 和 512890 的 2021-10-22 仅用各自前收盘估值，组合均无成交。研究区间的公司行动快照没有 ETF 现金分红记录。现金分红的模拟规则是前收持有人按除息日开盘价再投资，已另用合成案例验证，实际到账时间可能不同。 [512890 拆分及恢复交易公告](https://www.sse.com.cn/disclosure/fund/announcement/c/new/2021-10-25/512890_20211025_1_lJ5GeyLb.pdf) · [159915 停牌提示](https://pdf.dfcfw.com/pdf/H2_AN202102081459963456_1.pdf) · [159915 分红档案](https://fundf10.eastmoney.com/fhsp_159915.html) · [512890 分红档案](https://fundf10.eastmoney.com/fhsp_512890.html)
- **账本与独立回撤**　独立方法每日用未复权 ETF 价格乘实际份额，总收益法则用向前累乘的公司行动因子。{audit['trades_reconciled']} 笔成交的信号日、开盘日、买卖额及费用相符。独立净值与第一阶段逐日净值的最大绝对差为 {audit['max_abs_nav_difference_cny']:.2e} 元。日收益连乘与每日净值相符，费用明细加总为 {number(audit['cumulative_cost'])} 元。独立原始份额法用运行峰值扫描得到最大回撤，峰日为 {audit['mdd_peak_date']}，谷日为 {audit['mdd_trough_date']}。
- **偏差**　两只 ETF 是当前研究指定且历史上存续的标的。这不是从全部历史 ETF（含终止上市者）构造的点时样本，所以不能估计策略对任意基金池的普适性。指数历史及行情来自事后下载的固定快照，无法复核所有原始发布时间或供应商修订。所用公开规则可能受作者所见历史影响，选定两只 ETF 及历史切点也可能引入事后选择；逐项敏感性分析仅描述脆弱性。涨跌停、最小交易单位和开盘实际可成交量会使真实执行偏离模拟。

{comparisons(stats, annual)}

## 指标口径

令 `V₀` 为该报告区间前一收盘净值或初始本金，`Vₜ` 为第 `t` 个收盘净值，`rₜ = Vₜ/Vₜ₋₁ − 1` 为含交易费的日收益，`n` 为本区间交易日数。所有年化指标按每年 252 个交易日折算。

| 指标 | 通俗解释和计算 |
| --- | --- |
| 累计收益 | 期末较起点涨跌多少，`Vₙ/V₀ − 1 = Π(1+rₜ) − 1`。 |
| CAGR | 把整段增长折算为每年相同的复合增长率，`(Vₙ/V₀)^(252/n) − 1`。 |
| MDD | 从先前高点跌得最深的一次，`minₜ[Vₜ / max(V₀, …, Vₜ) − 1]`，以负数表示。 |
| 年化波动率 | 日收益围绕均值的摆动幅度，`std(rₜ, ddof=1) × √252`。 |
| 夏普比率 | 单位波动对应的平均超额收益，`平均日超额收益 / 日收益样本标准差 × √252`。年化无风险率采用 0%，无波动时比率未定义。 |
| 卡玛比率 | 年化收益与最大回撤幅度之比，`CAGR / abs(MDD)`，无回撤时未定义。 |
| 年化双边换手 | 每笔的绝对买卖额相加，除以该笔开盘交易前净值，再对全段求和后乘 `252/n`。切全仓大约记 200% 双边换手。 |
| 成交次数与交易成本 | 初始建仓和发生买卖的目标变化各计一个成交事件，多只 ETF 的买卖腿共用一个事件。调仓次数单列，排除初始建仓。费用为每笔成交额乘每边费率，再累加。 |
| 最长回撤持续时间 | 低于该区间历史高点的最长连续交易日数，包含样本末仍未恢复的回撤。回到原高点即结束。 |
| 逐年收益 | 每个自然年最后一个样本收盘净值除以该年首个样本前的收盘净值，再减 1。部分年份按实际覆盖区间计算。 |

{reliability(stats, stages, starts, omitted, parameters, experiments)}

## 产物与复跑

- [分段绩效](performance.csv) · [逐年数据](annual_returns.csv) · [并排信号](index_signals.csv)
- [开仓日期实验](start_date_experiments.csv) · [单次事件略过](omitted_events.csv) · [阶段贡献](stage_contributions.csv) · [参数表](sensitivity.csv)
- [第一阶段独立审计](phase1_audit.json) · [数据审计及哈希](data_audit.json)
{link_lines}

项目新增代码位于 `stage2/`。在项目根目录执行 `python -m stage2 --output-dir results_stage2_recheck` 可向新目录复跑。回归测试可用 `python -m unittest discover -s stage2/tests -v`。默认输入仍为原 `data/` 与 `results/`。
"""
    (destination / REPORT_NAME).write_text(text, encoding="utf-8")
