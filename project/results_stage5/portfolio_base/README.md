# 5.4.2 整体资产组合基础回测结果

六种预登记情景，各运行 A–E 五组。字段值以元、份额或小数比例标注，时间为北京时间交易日期，CSV 压缩格式可直接用 Pandas 读取。

| 内容 | 数据文件 |
| --- | --- |
| 组合及数据范围 | [初始资金配比](allocations.csv) · [覆盖日期](coverage.csv) · [估值/成交日历和价格](calendar_and_marks.csv.gz) |
| 组合逐日净值和底层市值权重 | [ETF 五类情景](etf_daily.csv.gz) · [理论层](theory_daily.csv.gz) · [各模块净值、实际和名义权重、现金和应收](module_ledger.csv.gz) |
| 绩效与路径 | [总量统计](performance.csv) · [逐月与逐年](period_performance.csv) · [滚动各窗口](rolling.csv.gz) · [完整与截尾汇总](rolling_summary.csv) · [相对 A](relative_to_A.csv) |
| 成交及公司行动 | [计划、信号和执行](execution_plan.csv) · [逐笔模拟与费用](trades_and_costs.csv) · [登记、应收、锁定、释放及拆分](corporate_action_journal.csv) |
| 对照和分解 | [主备债券、费用和分红口径](bond_fee_dividend_comparisons.csv) · [实际风险暴露](exposure_summary.csv) · [模块和相对 A 归因](module_attribution.csv) · [历史阶段归因](holding_phases.csv) |
| 审计 | [原冻结复现及独立复算](independent_reconciliation.csv) · [独立重建的 C 路径](independent_C_paths.csv.gz) · [运行参数与数据哈希](manifest.json) · [文件保护](protected_files.json) · [实验运行日志](run.log) · [测试结果](test_results.txt) · [成果签名](release_manifest.json) |

`calendar_and_marks` 中共同报价和估值状态是历史观测，并保留停牌的真实报价空值。理论执行日期为收盘观察，部分 ETF 轮动交易的价格和份额为调整价等价单位。同期入场的 `signal_date` 字段引用先前已完成目标的日期，交易原因标明复制，`copied_old_target_from` 也单列。事件的公司行动与理想经济再投资在各自行标记。`holding_phases` 的组合总变动在每个模块行重复用于对照，按模块汇总应使用 `pnl` 或 `pnl_vs_A`。原始起止会话和 `complete` 区分不同长度的滚动窗。

[ETF 净值](charts/01_nav_etf.png) · [理论净值](charts/02_nav_theory.png) · [五组回撤](charts/03_drawdowns.png) · [收益/波动](charts/04_return_vs_volatility.png) · [收益/回撤](charts/05_return_vs_mdd.png) · [相对 A 净值比](charts/06_relative_to_A.png) · [权益暴露](charts/07_equity_exposure.png) · [底层权重](charts/08_underlying_weights.png) · [年度收益](charts/09_yearly.png) · [滚动超额](charts/10_rolling_excess.png) · [同期债券比较](charts/11_bond_same_period.png) · [模块贡献](charts/12_module_contributions.png)

[研究报告](../../../05-第五阶段/5.4-整体资产组合/5.4.2/5.4.2整体资产组合基础研究报告.md) · [复跑方法](../../stage5/portfolio_base/README.md)
