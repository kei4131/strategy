# 5.3-B 执行可行性补充研究 · 结果索引

[中文报告及六张图表](5.3补充研究报告.md) · [实现和复跑](../../stage5/execution_supplement/README.md) · [原任务、初审与预登记](../../../05-第五阶段/5.3-长周期与执行方式/README.md)

| 模块 | 文件 |
| --- | --- |
| B1 整手入场与收敛 | [入场明细 CSV.gz](realistic_entry_results.csv.gz)、[按月／季／年汇总](realistic_entry_summary.csv)、[首次共同目标与权重及净值](entry_convergence_comparison.csv) |
| B2 现金收益 | [各起点方案现金收益敏感性汇总](cash_yield_sensitivity.csv)、[冻结全期利息分解](cash_yield_full_period.csv) |
| B3 分批与取整 | [同档分批与取整对照](rounding_execution_comparison.csv) |
| B4 延迟 | [24 次单事件、6 次整体延迟的对照](individual_event_delay.csv)。整体情景按四个锚点展示，同一组的组合绩效重复。 |
| B5 相对路径 | [全期相对风险](relative_execution_path_risk.csv)、[全期 Q 曲线 CSV.gz](relative_execution_paths.csv.gz)、[事件配对窗口](paired_event_execution_results.csv)、[代表性事件日度路径](paired_event_paths.csv.gz) |
| B6 复跑与归因 | [54 项原结果复核](original_execution_recheck.csv)、[持仓段隔夜归因](overnight_attribution_check.csv)、[逐日隔夜与盘中核对](overnight_attribution_daily.csv)、[两份冻结账本对比](frozen_validation.json) |
| 实验档案 | [实施差异](实施差异与遗留问题.md)、[数据和参数清单](experiment_manifest.json)、[运行日志](run.log)、[原 5.3 复跑日志](original_replay.log)、[回归及导出测试](test_results.txt) |

`realistic_entry_results.csv.gz` 是 127,872 行原始 CSV 的无损压缩。Pandas 可以直接读取：`pd.read_csv("realistic_entry_results.csv.gz")`。日度全期 Q 曲线在两种目标机制历史一致时共用一个 `curve_id`。各收益、回撤和权重使用小数，`nav` 和费用以模拟元计；右截尾的固定期末数据留空。`initial_zero` 指已发起初始分配而无任何成交腿。无初始目标、缺资金、取整和有持仓仍余现见各自字段。
