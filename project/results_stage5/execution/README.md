# 5.3 长周期、初始入场与执行方式 · 结果索引

[中文研究报告](5.3长周期与执行方式研究报告.md) · [阶段档案](../../../05-第五阶段/5.3-长周期与执行方式/README.md) · [代码与复现命令](../../stage5/execution/README.md)

| 内容 | 输出 |
| --- | --- |
| 长周期与相对表现 | [全周期绩效](long_period_performance.csv)、[同期超额](relative_performance.csv)、[滚动与分期明细](rolling_excess_returns.csv)、[汇总](rolling_excess_summary.csv)、[代表净值路径](historical_paths.csv.gz) |
| 价格和全收益的信号口径 | [交叉实验绩效](signal_basis_comparison.csv)、[逐日对齐](signal_event_alignment.csv)、[一致率](signal_agreement.csv)、[按方向配对的提前和延迟](signal_event_leads.csv)、[仓位差](signal_weight_disagreement.csv) |
| 起点与入场 | [六种方案明细](initial_entry_results.csv)、[按时间与状态分层](initial_entry_summary.csv) |
| 一次性和分批 | [全部场景](staged_execution_results.csv)、[简表](staged_execution_summary.csv)、[订单与费用](execution_order_statistics.csv)、[实际与目标仓位路径](execution_path_error.csv) |
| 压力情景 | [固定和人工路径绩效](signal_error_stress.csv)、[四个叠加场景](combined_stress_results.csv)、[代表性逐日账本](representative_daily_ledgers.csv.gz) |
| 贡献与归因 | [持仓阶段](holding_stage_contribution.csv)、[单因素及顺序归因](performance_attribution.csv) |
| 复核 | [实验标识、数据与代码哈希](experiment_manifest.json)、[冻结模型复现](frozen_validation.json)、[执行与未覆盖范围](实施差异与遗留问题.md)、[运行日志](run.log)、[测试日志](test_results.txt) |

八组图表见[中文研究报告](5.3长周期与执行方式研究报告.md)。`nav` 使用模拟货币金额，收益、回撤、仓位和偏差为小数。右截尾的入场收益留空；`entry_growth` 与 `entry_dividend` 是入场开盘请求权重。下行和最长回撤均以交易日估计。底层行情继续使用前序阶段的文件，逐日组合只提供代表性结果。
