"""Write the Chinese report directly from computed results."""

from .config import SOURCE_URLS, STRATEGIES


def pct(value):
    return f"{value:.2%}"


def pp(value):
    return f"{value * 100:+.3f} 个百分点"


def comparison(frame):
    rows = ["| 本金（元） | 模型 | 年化收益 | 最大回撤 | 累计费用（元） | 平均资金利用率 | 平均仓位误差 |",
            "| ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
    for capital in (1000, 1498, 1500, 100000):
        chosen = frame.query("initial_capital == @capital and commission_bps == 3")
        for row in chosen.itertuples():
            label = {"fractional": "理想小数份额", "down": "向下取整", "min_error": "最小偏差"}[row.rounding]
            rows.append(f"| {capital:,} | {label} | {pct(row.cagr)} | {pct(row.max_drawdown)} | "
                        f"{row.transaction_cost:.2f} | {pct(row.mean_utilization)} | {pct(row.mean_target_error)} |")
    return "\n".join(rows)


def make_report(output, audit, main, fees, stress, frequency, converged):
    standard = main.query("scenario == 'main' and minimum == 5 and commission_bps == 3")
    chosen = main.query("strategy == 'rotation_75' and commission_bps == 3 and (rounding == 'fractional' or minimum == 5)")
    small, large = (standard.query("strategy == 'rotation_75' and rounding == 'min_error' and initial_capital == @p").iloc[0]
                    for p in (1000, 100000))
    small_down = standard.query("strategy == 'rotation_75' and rounding == 'down' and initial_capital == 1000").iloc[0]
    small100 = standard.query("strategy == 'rotation_100' and rounding == 'min_error' and initial_capital == 1000").iloc[0]
    order_range = fees.groupby("strategy").orders.agg(["min", "max"])
    subset = converged.query("strategy in ['rotation_75', 'rotation_100']")
    wins = subset.groupby("measure").smaller_at_high_capital.sum()
    count = int(subset.groupby("measure").size().iloc[0])
    stress_focus = stress.query("initial_capital == 1000 and strategy == 'rotation_75' and rounding == 'min_error'")
    expensive = stress_focus.query("scenario == 'price_level' and price_scale == 8").iloc[0]
    shocked = stress_focus.query("scenario == 'fee_shock'").iloc[0]
    base = main.query("initial_capital == 1000 and strategy == 'rotation_75' and rounding == 'min_error' and minimum == 1 and commission_bps == 3").iloc[0]
    late = stress_focus.query("scenario == 'later_start'")
    three = frequency.query("initial_capital == 1000 and strategy == 'rotation_75' and rounding == 'min_error' and minimum == 5 and assumed_switches_per_year == 3").iloc[0]
    high = fees.query("initial_capital == 1000 and strategy == 'rotation_75' and rounding == 'min_error' and cost_scenario == 'high_67'").iloc[0]
    main100 = audit["frozen_comparison"]["rotation_100"]
    comparators = standard.query("initial_capital == 1000 and rounding == 'min_error'")
    comp_rows = ["| 实验 | 期末资金（元） | 年化收益 | 最大回撤 | 夏普 | 订单 / 调仓 | 累计费用（元） |",
                 "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in comparators.itertuples():
        comp_rows.append(f"| {STRATEGIES[r.strategy]} | {r.ending_nav:,.2f} | {pct(r.cagr)} | "
                         f"{pct(r.max_drawdown)} | {r.sharpe:.2f} | {r.orders} / {r.actual_rebalances} | {r.transaction_cost:.2f} |")
    tab = "\n".join(comp_rows)
    order_lines = "；".join(
        f"{STRATEGIES[key]} {int(rr['min'])}–{int(rr['max'])} 笔"
        for key, rr in order_range.iterrows()
    )
    s = SOURCE_URLS
    markdown = f"""# 本金敏感性研究报告

## 主要结果

**在冻结行情中，大本金的组合更贴近目标仓位和理想模拟。** 最低佣金 5 元、比例佣金 3 bp、滑点 2 bp 时，75/25 最小偏差取整的平均仓位误差随本金由 1,000 元增至 100,000 元，从 **{pct(small.mean_target_error)}** 降至 **{pct(large.mean_target_error)}**，首次目标日起的平均资金利用率从 **{pct(small.mean_utilization)}** 升至 **{pct(large.mean_utilization)}**。相对理想模型的年化收益差分别为 **{pp(small.annualized_gap_to_ideal)}** 和 **{pp(large.annualized_gap_to_ideal)}**。

单次整手操作会带来离散跳变。1,000 元时，两种取整方法就产生了 {pct(small_down.cagr)} 和 {pct(small.cagr)} 的年化收益。更接近目标仓位与历史收益排序是两件事。1,498 元和 1,500 元均单独模拟，结果见下表。

## 研究范围与交易规则

冻结版本 **{audit['strategy_version']}**，快照 **{audit['snapshot_id']}**，截至 **{audit['cutoff']}**，账本 {audit['sessions']:,} 个交易日。继续使用创业板 399006 与红利低波 H30269 的比值和双窗口信号，分位数排除当天，近期窗口 1,250 日，连续确认 5 日，沿用确认月及模拟成交月限制。使用 159915 和 512890 当天可交易的开盘价分配份额、收盘价估值，信号收盘确认后才可在下一共同可交易开盘成交。中性时组合自然漂移。动态组合首次信号前持币，单持和 50/50 在共同样本的首个可交易开盘建仓，静态组合随后自然漂移。跨策略对照包括这段不同的现金等待期。

两只基金按二级市场规则使用 **100 份一手**。买入整手，卖出可卖整手，若处理不足一手的余额，则该零碎余额一次卖完。相同方向的整手和全部零碎余额在模型中可以计为一笔。模拟不会把 ETF 申购赎回的单位套用到二级市场。参考 [上交所证券交易规则]({s['sse']})、[上交所零碎余额申报说明]({s['odd']})、[深交所证券交易规则]({s['szse']})、[深交所历史交易规则]({s['szse_history']})和[深交所场内基金指南]({s['szse_etf']})。

份额用未复权成交价计算。512890 的 1:2 拆分于 2021-10-22 登记，账本在 2021-10-25 复牌后的首个可用新价格日将份额乘二。两天价格与份额口径成对估值，两个已确认的停牌日（{', '.join(audit['jointly_blocked_days'])}）跳过换仓，相关资产延用上一可用收盘价估值。冻结输入未记录现金分红，账本仍有现金分红处理并用构造案例测试。整数账本将已确认权益的现金分红记入现金，分红日期字段按输入的可用入账日处理。理想对照保留此前按复权收益等效再投资的惯例。参考 [512890 拆分结果与恢复交易公告]({s['split']})。

## 账本、成本与取整

- **日终权益** = 现金 + 两只 ETF 的实有份额 × 各自的收盘价。每次事件优先记录卖出，再从可用现金买入，同资产在同一事件按净变化计一笔。按照已发生的模拟订单扣费，零成交时不扣费。错过一手或一只资产时持有原有份额和剩余现金，等待下一次冻结目标事件。
- **佣金** = max(最低佣金，成交金额 × 比例佣金)。最低 0、1、5 元分别与比例 1、3、5、10 bp 组合。1 bp = 0.01%。成交金额以未复权历史开盘价 × 实际成交份额定义，**滑点**另按成交金额 × 2 bp 扣现金。冻结费用基准 3 bp 佣金 + 2 bp 滑点，67 bp 实验采用 65 bp 佣金 + 2 bp 滑点、最低佣金 0 元，用于隔离检验此前的单边成本假设。
- **向下取整**先按扣除比例费用后的目标金额计算份额，向下选可合法持有的份额。若最低佣金使预算不足，再逐手削减买入，直到两笔费用均能由当日现金覆盖。**最小偏差**在可买得起的整数份额中最小化 (|实际成长权重 − 目标成长权重| + |实际红利权重 − 目标红利权重| + 现金权重) / 2。量纲为权重差，包含闲置现金。数值并列时优先保留更少现金，再比较费用。两种方法均只用当日开盘价格和开盘前已知的现金、份额与信号。
- **资金不足**记录目标仍希望买入、但一手及其增量费用无法由余额支付的未成交买入方向。因目标本身小于一手、资金足够却选择不成交，及已买入但无法再买一手，分别计数。日志还标记双资产目标实际只持有一只或零只，以及目标整日无实际成交。
- 账户佣金、滑点和卖出后资金立即可用均为模拟输入。历史开盘价只用于指定成交价与数量，模型假设该价可完整成交，没有盘口数据支持实际报价队列、成交概率、费用逐分舍入或额外账单项目。

## 本金与执行结果

完整运行 {audit['case_count']:,} 个独立账本（主实验 {audit['main_cases']:,} 组、同费率的理想对照与压力情景），覆盖 {audit['daily_rows']:,} 行逐日数据和 {audit['filled_orders']:,} 笔成交。主实验中整数模型的累计订单数区间为 {order_lines}。一次调仓指首笔实际入场后的一个有成交的目标日。订单计数按 ETF、净方向和当日实际成交计算。

### 75/25 轮动示例

整数模型采用最低佣金 5 元、比例佣金 3 bp 和滑点 2 bp。理想行使用冻结成本 3 + 2 bp，允许小数份额。

{comparison(chosen)}

### 五个组合对照示例

本金 1,000 元，最小偏差取整，最低佣金 5 元，比例佣金 3 bp，滑点 2 bp。所有本金和费用组合见 CSV。

{tab}

### 误差由何产生

对照顺序为冻结费率小数份额、同费率小数份额、同费率无最低佣金整数份额、同费率有最低佣金整数份额。三段年化差之和等于相对冻结费率理想模型的年化差。比例费用影响由第一段度量，整手及由此产生的现金和资产偏离由第二段共同度量，最低佣金及其引发的数量变化由第三段度量。直接支付的最低费用增量另外按逐笔实际发生金额估计。三段效果都依赖实际路径，不能当作独立且固定的年化拖累。

在上述费用下，75/25 的 1,000 元例子累计支付 {small.transaction_cost:.2f} 元，其中最低佣金相对比例费用的直接增量为 {small.commission_floor_uplift:.2f} 元。该例整手与现金综合影响为 {pp(small.lot_and_cash_effect)}，加入最低佣金后再变化 {pp(small.minimum_increment_effect)}。同本金的 100% 轮动，两段分别为 {pp(small100.lot_and_cash_effect)} 和 {pp(small100.minimum_increment_effect)}。75/25 的 100,000 元例子中，最低佣金直接增量为 {large.commission_floor_uplift:.2f} 元，剩余差异来自整手及现金路径。直接金额描述实际扣费，年化差也包含份额变化后的历史涨跌。

75/25 与 100% 各按取整方法、最低佣金分组。用 ≤5,000 元组和 ≥30,000 元组的中位数比较，年化收益绝对差、仓位误差及首次目标日起的闲置现金分别有 **{wins['absolute_gap']}/{count}、{wins['mean_target_error']}/{count}、{wins['mean_active_idle_cash']}/{count}** 组在高本金组更小。该统计检验总体收敛，无需每个相邻本金单调变化。若要区分现金等待与整手影响，可对照全期现金比例和自首次目标日起的现金比例。

## 压力情景

| 情景 | 口径与观察 |
| --- | --- |
| 每年切换 1、2、3 次 | 人工频率预算，按历史后续目标日的实际平均订单数和实付最低佣金增量外推，含无成交日。75/25、1,000 元、最小偏差、最低 5 元时，假设一年切换 3 次，最低佣金年度增量为 {three.annual_floor_uplift_estimate:.2f} 元（本金的 {pct(three.annual_floor_uplift_on_initial)}）。跳变后的路径与复利没有从历史中补造。 |
| 成交价格水平变化 | 人工用 0.5、2、4、8 均匀缩放两只 ETF 的开收盘价，保留相同相对收益和拆分比率。1,000 元的 75/25 最小偏差组合在 8 倍价格下有 {int(expensive.missing_dual_targets)} 个目标日未能同时持有两只 ETF，实付成本 {expensive.transaction_cost:.2f} 元。 |
| 费用突然提高 | 假设自 2024-01-10 起最低佣金由 1 元升至 5 元，比例佣金由 3 bp 升至 65 bp，滑点维持 2 bp。1,000 元的 75/25 最小偏差组合年化从 {pct(base.cagr)} 变为 {pct(shocked.cagr)}。另有全期 67 bp、无最低佣金的实验，对应年化 {pct(high.cagr)}。 |
| 入场日期变化 | 真实历史子区间重放，保留分位数预热，空仓启动，不承接切片前的模拟仓位。测试 2020-01-02、2021-01-04、2023-01-03、2024-01-02。示例组合的子区间年化介于 {pct(late.cagr.min())} 和 {pct(late.cagr.max())}，各组回测期长度和可捕捉的风格段数不同。 |

## 指标读法

- **期末资金与累计收益**使用日终权益 V。累计收益为 V末 / V初 − 1。**复合年化收益**为 (V末 / V初)^(252 / 交易日数) − 1，用同一复利速度表示历史增长。
- **最大回撤**取 V当日 / 当时历史最高权益 − 1 的最小值，初始资金纳入历史峰值。**夏普比率**取日收益均值 ÷ 日收益样本标准差，再乘 √252，模拟无风险利率为 0。
- **闲置现金**为日终现金 ÷ 日终权益，按日等权平均。资金利用率为 1 − 闲置现金比例，主图从首次目标日计，包含该日起未能成交的日期。全期值另报。**平均与最大仓位误差**在计划目标日，以成交和扣费后的开盘估值相对目标计算，包含未成交目标。
- **累计成本率**图采用总佣金与滑点 ÷ 初始本金，CSV 同时提供以累计成交金额为分母的有效成本率。**年化差**以年化收益百分点表示。固定最低佣金造成的直接增量为 ∑(实付佣金 − 成交名义金额 × 比例佣金)。

## 审计与结论

- 每条账本逐日核对持有份额、现金收支及日终权益三条恒等式，并检查单笔成交后余额。代码测试覆盖合法整手及零碎卖出、佣金与独立滑点、公司行动、价格及信号时点和未来行情扰动。
- 取消整手和最低佣金后，使用旧引擎独立核对 1,910 日净值和成本，两版本均复现第四阶段。75/25 期末 **{audit['frozen_comparison']['rotation_75']['checked_metrics']['ending_nav']:,.2f} 元**，100% 期末 **{main100['checked_metrics']['ending_nav']:,.2f} 元**。逐日最大差异和成交日期在 [冻结基准校验](frozen_validation.json)。
- 本金、价格、最低佣金和取整会共同影响成本和仓位，差异在该样本随资本增大总体缩小。冻结样本仅有三次后续轮动，成本模型和价格压力实验只能说明这一执行结构对输入的反应。真实报价、资金规模变化及未来规则需要新的数据单独检验。历史容差未转化为交易门槛。

## 图表及结果索引

![75/25 轮动的本金、风险、费用及仓位](charts/rotation_75_capital.png)

![100% 轮动的本金、风险、费用及仓位](charts/rotation_100_capital.png)

![价格、费用突升和频率压力情景](charts/stress.png)

- [本金绩效](capital_performance.csv) · [费率与差异分解](fee_sensitivity.csv) · [交易后的权重误差](allocation_error.csv) · [现金利用率](cash_utilization.csv)
- [全部案例索引](case_index.csv) · [逐笔模拟成交目录](trade_logs/) · [逐日资金账本目录](daily_ledgers/) · [拆分与分红流水](corporate_actions.csv)
- [压力情景](stress_tests.csv) · [假设切换频率](switch_frequency.csv) · [收敛诊断](convergence.csv) · [测试结果](test_results.txt) · [运行日志](run.log)

逐日账本以本金分文件，每个文件包含该本金的所有案例。采用 Parquet 压缩保存，按案例编号读取，例如在结果目录运行以下 Python 代码。

```python
import pandas as pd

cases = pd.read_csv("case_index.csv")
cfg = cases.query(
    "initial_capital == 1000 and strategy == 'rotation_75' and "
    "scenario == 'main' and rounding == 'min_error' and minimum == 5 and commission_bps == 3"
).iloc[0]
ledger = pd.read_parquet("daily_ledgers/1000.parquet", filters=[("case_id", "=", cfg.case_id)])
print(ledger[["date", "growth_shares", "dividend_shares", "cash", "nav"]].tail())
```
"""
    (output / "本金敏感性研究报告.md").write_text(markdown, encoding="utf-8")
