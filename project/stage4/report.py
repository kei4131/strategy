"""Write the stage-four Chinese Markdown with results from the current run."""

import pandas as pd

from .config import CUTOFF, RANDOM_SEED, SOURCE_LINKS


TITLE = "第四阶段研究报告.md"
DATA_TITLE = "数据交叉验证报告.md"
STRATEGIES = {"rotation_75": "75/25", "rotation_100": "100%"}
MEASURES = {"cagr": "CAGR", "max_drawdown": "最大回撤", "sharpe": "夏普"}
FAMILIES = {"switch_dates": "随机切换日期", "holding_stages": "随机持仓阶段"}
NAMES = {
    "price_index_theory": "价格指数理论", "total_index_theory": "全收益指数理论（价格信号）",
    "total_index_signal": "全收益指数理论（全收益信号）",
    "price_index_no_backfill": "价格指数理论（仅发布后预热）",
    "etf_extended_open": "ETF 模拟（长预热、开盘）",
    "etf_extended_close": "ETF 模拟（长预热、收盘）", "etf_frozen_open": "ETF 模拟（冻结预热、开盘）",
}
PERIODS = {"long": "长理论期", "joint": "共区间", "matched_warmup": "匹配预热对照"}
CASES = {
    "baseline": "冻结基准", "observed_halts": "历史实际停牌",
    "both_drop_20%": "双 ETF 同跌 20%", "persistent_ratio_x0.65": "比值持续偏低 35%",
    "persistent_ratio_x1.35": "比值持续偏高 35%", "hypothetical_halt_at_fill": "成交开盘遇假设停牌",
}


def case_label(value):
    for key, name in (
        ("delay_", "额外延迟"), ("cost_", "每边成本"), ("target_drop_", "单次目标下跌"),
        ("each_target_drop_", "逐笔目标下跌"), ("omit_", "略过成交"),
    ):
        if value.startswith(key):
            return f"{name} {value[len(key):]}" + (" 日" if key == "delay_" else "")
    return CASES[value]


def pct(value):
    return "未定义" if pd.isna(value) else f"{value:.2%}".replace("-", "−")


def fixed(value, places=2):
    return "—" if pd.isna(value) else f"{value:,.{places}f}".replace("-", "−")


def day(value):
    return "—" if pd.isna(value) else str(pd.Timestamp(value).date())


def measure(key, value):
    return fixed(value) if key == "sharpe" else pct(value)


def table(header, rows):
    return "\n".join(["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
                     + ["| " + " | ".join(map(str, row)) + " |" for row in rows])


def out(path, sections):
    path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")


def data_report(output, manifest, cross, impact, signals, perf, actions):
    providers = {key: item["provider"] for key, item in manifest["sources"].items()}
    missing = impact["index_days_using_frozen_quote"]["close_dividend"]
    sets = {key: set(zip(rows.signal_date, rows.execution_date, rows.direction))
            for key, rows in signals.groupby("experiment")}
    change = len(sets["frozen"] ^ sets.get("alt_indices", set()))
    original = perf.loc[perf.case.eq("frozen")].set_index("strategy")
    out(output / DATA_TITLE, [
        "# 数据交叉验证报告",
        f"冻结行情截止 {CUTOFF}。各源代码、历史覆盖、失败查询和文件哈希见 [来源清单](source_data/manifest.json)。多家独立发布渠道仍可能共享交易所和指数编制方底层行情。",
        table(["输入", "提供方", "行数", "起始", "截止", "请求异常数"], [
            [key, item["provider"], item.get("rows", "—"), item.get("start", "—"), item.get("end", "—"), len(item["errors"])]
            for key, item in manifest["sources"].items()
        ]),
        "## 历史报价对账",
        table(["标的", "对照发布方", "共享日期", "仅基准", "仅备选", "收盘最大绝对差", "平均绝对误差（bp）"], [
            [r.code, providers[r.alternative], r.shared_dates, r.baseline_only, r.alternative_only,
             fixed(r.max_absolute_difference, 5), fixed(r.mean_absolute_bps, 5)]
            for r in cross.loc[cross.field.eq("close")].itertuples(index=False)
        ]),
        f"国证 399006 的缺报日使用同标的腾讯日线。H30269 有 {missing:,} 个冻结交易日缺备用发布方报价，换源实验在这些日期保留原始中证真实数据。东方财富长区间请求失败，TradingView 的实际覆盖与误差见上表。中证接口重取用于长历史，并非额外独立发布方。交叉验证的交易日差异也包括供应商范围差和历史休市占位。 [TradingView 指数页](https://cn.tradingview.com/symbols/SSE-H30269/)",
        "![共同观测日的价格差异](charts/source_close_differences.png)",
        "## 分红和份额拆分",
        table(["ETF", "复权共有日期", "冻结现金分红", "冻结拆分", "腾讯倍率阶跃", "最大倍率差（bp）"], [
            [r.code, r.observed_dates, r.frozen_cash_events, r.frozen_split_events,
             r.tencent_factor_steps, fixed(r.max_normalized_factor_error_bps, 3)] for r in actions.itertuples(index=False)
        ]),
        "将腾讯后复权收盘除以未复权收盘并归一期初，用超过 0.5% 的日倍率变动核对公司行动。512890 的 1:2 拆分以公开公告核实。分红证据限于原档记录及另一个供应商的复权倍率，不能由价格一致性证明逐年现金分红披露完整。 [512890 拆分公告](" + SOURCE_LINKS["split"] + ") · [159915 基金文件](" + SOURCE_LINKS["growth_fund"] + ") · [512890 基金文件](" + SOURCE_LINKS["dividend_fund"] + ")",
        "## 比值、分位数、信号与净值",
        f"指数比值最大差 {impact['ratio_max_abs_difference']:.8f}。全历史和近期分位数最大差分别为 {impact['expanding_rank_max_abs_difference'] * 100:.4f} 和 {impact['recent_rank_max_abs_difference'] * 100:.4f} 个百分点。候选状态变化 {impact['candidate_days_changed']} 日，确认状态变化 {impact['confirmed_days_changed']} 日，信号日、成交日和方向三元组的对称差为 {change} 项。",
        table(["换源情形", "权重", "期末净值差（元）", "最大逐日净值差（元）", "CAGR", "最大回撤"], [
            [{"frozen": "冻结", "alt_indices": "指数", "alt_etfs": "ETF", "both": "指数和 ETF"}[r.case], STRATEGIES[r.strategy],
             fixed(r.ending_nav - original.at[r.strategy, "ending_nav"]), fixed(r.max_nav_difference), pct(r.cagr), pct(r.max_drawdown)]
            for r in perf.itertuples(index=False)
        ]),
        "[逐字段行情](cross_quote_differences.csv) · [逐日指标](cross_indicator_daily.csv) · [目标与成交日期](cross_signal_dates.csv) · [公司行动](cross_etf_actions.csv) · [因子阶跃](cross_etf_factor_steps.csv) · [换源绩效](cross_performance.csv)",
    ])


def write_all(output, manifest, cross, impact, signals, impact_stats, actions, long, coverage,
              grid, grid_stats, neighborhood, warmup, mc, pair, budget, stress, systems, windows, stats, frozen):
    data_report(output, manifest, cross, impact, signals, impact_stats, actions)
    full = stats.loc[stats.period.eq("historical_full")].set_index("strategy")
    hold = stats.loc[stats.period.eq("retrospective_holdout")].set_index("strategy")
    l75 = long.loc[long.period.eq("long") & long.strategy.eq("rotation_75")].set_index("experiment")
    base = grid.loc[grid.baseline_parameters].iloc[0]
    grid_summary = grid_stats.loc[grid_stats.group.eq("all")]
    adjacent = int(neighborhood.near_base_return_and_risk.sum())
    stop = stress.loc[stress.strategy.eq("rotation_75") & stress.scenario.str.startswith("omit_")]
    worst = stop.loc[stop.cagr.idxmin()]
    scores = mc.loc[mc.metric.eq("cagr"), "percentile"]
    missing = impact["index_days_using_frozen_quote"]["close_dividend"]
    paired = pair.loc[pair.family.eq("holding_stages")].set_index("metric")
    out(output / TITLE, [
        "# 第四阶段 · 创业板与红利低波轮动最终验证",
        f"冻结行情截止 **{CUTOFF}**。75/25 主版本全期 CAGR 为 **{pct(full.at['rotation_75','cagr'])}**，最大回撤 **{pct(full.at['rotation_75','max_drawdown'])}**。100% 对照为 {pct(full.at['rotation_100','cagr'])} 和 {pct(full.at['rotation_100','max_drawdown'])}。两种权重都只有 3 次建仓后的切换。结论仅用于历史研究。",
        "## 固定策略和指标",
        "399006 与 H30269 的收盘比值对照当天以前的扩张分布与 1250 日窗口。两侧门槛分别为 10%／15% 和 90%／85%，连续 5 日确认。重复方向维持份额，信号月及成交月各最多一次，下一共同可交易 ETF 开盘模拟成交。75/25 与 100% 使用相同信号，初始现金 100,000 元，单边 5 bp。",
        "日收益为 Vₜ/Vₜ₋₁ − 1。累计收益为 Vₙ/V₀ − 1，CAGR 为 (Vₙ/V₀)^(252/n) − 1，即等效每年复合增长率。最大回撤是相对截至当日历史峰值的最深跌幅，写作 minₜ[Vₜ/max(V₀,…,Vₜ) − 1]。夏普为 √252 × 平均日超额收益 ÷ 日收益的样本标准差，无风险率设 0%，日波动为零时夏普未定义。轮动次数扣除初次建仓。",
        "## 独立行情复核",
        f"[数据交叉验证报告]({DATA_TITLE}) 记录四种标的的日期和价格、分红与份额拆分，以及切换数据源后的信号、成交和净值。报价空档使用原真实记录进行有覆盖区间的对照。",
        "## 延长预热与长周期回测",
        f"价格与全收益配对历史分别始于 {coverage['price_pair_first']} 和 {coverage['total_pair_first']}。创业板两指数于 2010-06-01 发布，H30269 于 2013-12-19 发布。共同价格历史中有 {coverage['price_observations_prior_to_dividend_launch']} 日早于红利低波发布，仅用于预热。H20269 独立首次披露的日期仍待核实，使用同族价格指数发布日期标识追溯分界。 [深交所公告](" + SOURCE_LINKS["cni_method"] + ") · [中证指数资料](" + SOURCE_LINKS["csi_fact"] + ")",
        f"价格长样本的首个有效近期分位是 {coverage['warmup']['price']}，正式发布后才开始预热是 {coverage['warmup']['post_publication']}。理论共同区间为 {coverage['long_start']} 至 {coverage['long_end']}，ETF 共区间从 {coverage['joint_start']} 起。指数理论用下一共同交易日收盘，ETF 主实验使用真实开盘，另跑 ETF 次日收盘对照。两类指数实验先共同用价格信号，再换成含现金分红再投资的全收益比值检测信号变化。",
        table(["区间", "实验", "权重", "起止", "累计收益", "CAGR", "MDD", "夏普", "轮动"], [
            [PERIODS[r.period], NAMES[r.experiment], STRATEGIES[r.strategy], f"{r.start} 至 {r.end}", pct(r.total_return),
             pct(r.cagr), pct(r.max_drawdown), fixed(r.sharpe), r.rebalances] for r in long.itertuples(index=False)
        ]),
        "![不同口径的净值路径](charts/long_history.png)",
        "[覆盖与日期空档](long_coverage.json) · [长周期绩效](long_performance.csv) · [逐日净值](long_daily.csv) · [模拟成交](long_trades.csv)",
        "## 参数组合稳健性",
        f"{len(grid):,} 个组合使用相同 ETF 日期与初始现金重启。每侧的全历史阈值至少与近期同样严格。两个方向均为 50% 时保留一条期初等权后漂移对照，以免按方向参数重复生成等权组合。",
        table(["近期窗口", "首个有效分位日", "首个 ETF 可起算日", "公平共同起点"], [
            [r.window, day(r.first_valid_rank), day(r.first_etf_session_with_rank), day(r.common_comparison_start)]
            for r in warmup.itertuples(index=False)
        ]),
        table(["指标", "有效组数", "P05", "中位数", "P95", "基准值", "基准百分位"], [
            [MEASURES[r.metric], r.count, *[measure(r.metric, x) for x in (r.p05, r.median, r.p95, r.baseline)],
             pct(r.percentile)] for r in grid_summary.itertuples(index=False)
        ]),
        f"固定参数在共同区间重启后轮动 {base.rotations} 次。全部组合轮动数为 {grid.rotations.min()}–{grid.rotations.max()}。改动一个网格刻度的 {len(neighborhood)} 组中有 {adjacent} 组 CAGR 在 3 个百分点以内、最大回撤恶化在 5 个百分点以内。容差是本报告用来描述局部退化的刻度。",
        "![参数分布](charts/parameter_distributions.png)",
        "![窗口与确认天数热力图](charts/parameter_heatmaps.png)",
        "[全网格](parameter_grid.csv) · [预热差异](parameter_warmup.csv) · [分布摘要](parameter_distribution.csv) · [相邻参数](parameter_neighborhood.csv)",
        "## 蒙特卡洛条件随机轮动",
        f"固定种子 {RANDOM_SEED}。共有 20,000 个不同模型内的随机日程序列，分别施加 75/25 与 100% 得 40,000 条路径。保留同样资本、首次建仓开盘、起始方向、三次交替切换、成本和价格，且每成交月仅一次，两只 ETF 同时可交易。",
        f"随机日期从可交易日抽取并匹配成长偏向会话数至 ±{budget['tolerance_sessions']} 日。随机持仓阶段重分同向两段长度，严格保留成长 {budget['growth']} 日、红利 {budget['dividend']} 日的目标方向预算。实际权重会随行情漂移。",
        table(["随机模型", "权重", "指标", "原策略", "随机中位数", "原策略百分位", "随机严格超过"], [
            [FAMILIES[r.family], STRATEGIES[r.strategy], MEASURES[r.metric], measure(r.metric, r.original),
             measure(r.metric, r.median), pct(r.percentile), pct(r.fraction_exceeding)] for r in mc.itertuples(index=False)
        ]),
        f"在持有时长固定的配对路径中，75/25 回撤较浅的比例是 {pct(paired.at['max_drawdown','fraction_75_greater'])}，CAGR 较高的比例是 {pct(paired.at['cagr','fraction_75_greater'])}。百分位是随机结果低于或等于原结果的份额，超过率仅计严格大于。最大回撤为负值，分数较高表示回撤较浅。",
        "![两种随机模型的分布](charts/random_distributions.png)",
        "[全部路径摘要及日期](monte_carlo.csv) · [百分位](monte_carlo_summary.csv) · [成对权重比较](monte_carlo_paired.csv)",
        "## 压力测试",
        "历史重放采用真实价格，逐项延迟、增加费用或略过信号。人工冲击包括 2024-01-10 模拟成交后跌价、在每一次目标成交后重复跌价、2023–2024 年持续改变信号比值，以及在原成交日构造停牌。停牌资产采用前收，只在两只 ETF 都可交易时完成模拟成交。缺报导致拒绝发布而保留原快照。",
        table(["75/25 情景", "期末净值变化（元）", "CAGR", "最大回撤", "谷底后首次恢复"], [
            [case_label(r.scenario), fixed(r.delta_ending_nav_vs_frozen), pct(r.cagr), pct(r.max_drawdown),
             f"{int(r.sessions_trough_to_recovery)} 个交易日" if r.recovery_observed else "样本末未恢复"]
            for r in stress.loc[stress.strategy.eq("rotation_75")].itertuples(index=False)
        ]),
        "恢复指最大回撤谷底之后，净值首次收盘达到回撤前峰值的交易日数。右截尾时保留截止后仍待观察的信息。数据演练中五次接口超时和一次 ETF 缺报均触发保护，故障前后的同一快照逐日净值相同。",
        "![压力路径](charts/stress_paths.png)",
        "实际历史窗口沿用当时持仓、逐窗口用起点前一收盘归一，不再次建仓。下面三段描述已发生的市场变化。",
        table(["历史起止", "权重", "窗口累计收益", "窗口最大回撤", "谷后恢复"], [
            [f"{r.start} 至 {r.end}", STRATEGIES[r.strategy], pct(r.total_return), pct(r.max_drawdown),
             f"{int(r.sessions_trough_to_recovery)} 日" if r.recovery_observed else "到窗口末未恢复"]
            for r in windows.itertuples(index=False)
        ]),
        "[全部压力指标及恢复](stress_results.csv) · [逐日路径](stress_daily.csv) · [真实历史窗口](stress_observed_windows.csv) · [各情景成交](stress_trades.csv) · [系统结果](stress_system.csv) · [故障日志](stress_system_logs.json)",
        "## 统计可靠性",
        f"冻结历史中 75/25 日收益一阶自相关为 {fixed(full.at['rotation_75','lag1_autocorrelation'], 3)}，三次切换限制了可归纳的事件数。2023 年起的事后留出段里，75/25 与 100% 的 CAGR 为 {pct(hold.at['rotation_75','cagr'])} 和 {pct(hold.at['rotation_100','cagr'])}，分别只含 {hold.at['rotation_75','rebalances']} 次后续切换。用历史日期划分的留出段与未来尚未观察的行情是两类证据。",
        f"原策略 CAGR 在随机对照中的百分位为 {pct(scores.min())}–{pct(scores.max())}，属于条件分布上尾。同一历史序列在所有随机化中保留，其序列相关性、已有风格阶段与少量切换不会因抽样一万次而消失。该上尾排名不能证明未来收益概率或统计显著性。75/25 在原路径上的回撤较浅，复合收益较低。",
        f"略过 {worst.scenario[5:]} 成交后，75/25 CAGR 变为 {pct(worst.cagr)}。长理论期中 75/25 的价格指数 CAGR 为 {pct(l75.at['price_index_theory','cagr'])}，同用价格信号的全收益指数 CAGR 为 {pct(l75.at['total_index_theory','cagr'])}，改用全收益信号为 {pct(l75.at['total_index_signal','cagr'])}。指数理论与 ETF 的交易成本、跟踪差异和执行时点共同影响结果。",
        "## 冻结和复跑",
        f"冻结版本为 `{frozen['strategy_version']}`，主代码 SHA-256 为 `{frozen['code_version']}`。策略规则、输入哈希、截止日持仓与前瞻基准见 [冻结清单](frozen_baseline.json)。在项目根目录执行 `python -m stage4 --source-dir results_stage4/source_data --output-dir results_stage4_recheck` 可重新生成结果。",
        "[统计 CSV](statistical_reliability.csv) · [运行日志](run.log) · [测试结果](test_results.txt)",
        "## 最终研究结论",
        "### 已通过的检验",
        "- 批量引擎与原单路径账本对账，固定参数、窗口和随机种子可复跑。",
        "- 已覆盖日期完成行情换源、信号及净值复核，512890 拆分通过公告与倍率对照。",
        "- 两类故障演练均拒绝损坏或不完整更新，保留上次有效快照。",
        "### 未通过的检验",
        "- 对所有关键切换均不敏感的假设。略过单个事件可明显改变全期收益，近期窗口与确认日相邻组合也会改变结果。",
        "- 现有结果未达到支持独立样本统计显著性的证据要求。有限的实际切换与同一条历史行情不足以进行有解释力的正式显著性检验。",
        "### 因数据限制无法完成的检验",
        f"- 冻结窗口仍有 {missing:,} 日缺 H30269 的备用发布方报价，无法把全部信号输入换成另一家发布源复算。更早的 ETF 组合场内交易、基金逐年现金分红档案的独立完备核验以及指数历史版本的点时重建同样受限。",
        "### 仍需通过未来行情检验的假设",
        "- 冻结信号能否在新市场阶段重复出现以及 75/25 的回撤缓冲能否持续。检验从截止日后首个已核验交易日开始。",
    ])
