# 5.4.5 极端市场与组合失效压力测试

本目录保存授权运行的历史观察、人工固定持仓和 S4 执行诊断。人工场景没有发生概率，损失只属于所设路径。

| 内容 | 文件 |
| --- | --- |
| 结论与方法 | [中文研究报告](5.4.5极端市场与组合失效压力测试报告.md) · [一页通俗结论](一页核心结论.md) |
| 历史极端事件 | [覆盖](historical/coverage.csv) · [事件数量及状态](historical/event_counts.csv) · [事件和去重记录](historical/events.csv) · [全部资产选择审计](historical/selector_audit.csv.gz) · [回撤、暴露和恢复](historical/event_metrics.csv) · [损益归因](historical/event_attribution.csv) · [条件相关](historical/event_correlation.csv) |
| 长期跑输 | [全期](relative/full_period.csv) · [全期持续落后](relative/full_period_lag_episodes.csv) · [完整及尾截窗口](relative/windows.csv.gz) · [窗内落后和追平](relative/lag_episodes.csv.gz) |
| 人工固定份额 | [底层路径](synthetic/paths.csv.gz) · [固定净值](synthetic/fixed_ledger.csv.gz) · [G/V 与平坦对照](synthetic/fixed_metrics.csv) · [顺序交换配对](synthetic/pair_metrics.csv) |
| S4 独立分支 | [运行状态](execution/status.json) · [可执行性](execution/feasibility.csv) · [配对差异](execution/paired_differences.csv) · [独立对账](execution/independent_checks.csv) · [逐日账本](execution/daily.csv.gz) · [订单状态](execution/orders.csv.gz) · [模拟成交](execution/trades.csv.gz) · [资金及锁定](execution/cash_and_actions.csv.gz) |
| 工程证据 | [已提交的正式预登记](../../../05-第五阶段/5.4-整体资产组合/5.4.5/5.4.5正式实验预登记.md) · [实现与复现命令](../../stage5/portfolio_stress/README.md) · [运行日志](run.log) · [测试记录](test_results.txt) · [环境、版本及哈希](experiment_manifest.json) |

图表为[历史事件回撤](charts/01_historical_drawdown.png)、[长期相对净值](charts/02_relative_wealth.png)、[初始持仓及路径顺序](charts/03_ideal_path_order.png)和[S4 现实执行配对](charts/04_execution_differences.png)。

金额为人民币或名义人民币，比例列以小数存储。计划会话为历史交易/观察日索引或人工 D 序号。压缩 CSV 可由 Pandas 直接读取。事件表内的候选、左截尾、重复和未确认行仍用于审计；主统计采用 `selected`，完整观察期还须核对 `complete`。理论路径没有可成交开盘。各场景的账本有自身识别键，不能跨场景累加损益。
