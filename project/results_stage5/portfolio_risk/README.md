# 5.4.3 风险贡献和分散化结果

分为 ETF 主样本、理论主样本以及 511010/511520 同期样本，另有 ETF/理论的匹配区间。收益、波动和权重默认小数表示，损益金额为人民币元。日期为北京时间交易日期。年化尺度为 252 个会话。

| 内容 | 文件 |
| --- | --- |
| 配对行情与相关性 | [单日或区间收益](asset_returns.csv.gz) · [全样本和年度](correlation_summary.csv) · [滚动轨迹](correlation_rolling.csv.gz) · [滚动分位数和极值](correlation_rolling_summary.csv) |
| 静态与动态风险 | [静态估计](static_risk.csv) · [实际方差及波动贡献](actual_risk.csv) · [实际滚动贡献](risk_rolling.csv.gz) · [组合逐日损益](pnl_daily.csv.gz) · [模块执行时钟损益](pnl_execution_clock_by_module.csv.gz) |
| 条件分析 | [收益和损失缓解](conditional_returns.csv) · [底层及模块相关](conditional_correlation.csv) · [条件风险贡献](conditional_risk.csv.gz) |
| 等风险和等待 | [规模诊断](equal_risk.csv) · [逐日滞后倍率](point_in_time_scalers.csv.gz) · [全期和建仓前后暴露](exposure_waiting.csv) |
| 分段及回撤 | [阶段绩效、超额与方差](phase_results.csv) · [阶段底层风险](phase_risk.csv) · [阶段底层相关](phase_correlation.csv) · [去掉关键阶段](drop_key_phase.csv) · [峰谷损益](drawdown_pnl.csv) |
| 底层与模块的跨层对照 | [配对日及上一个有效标签](paired_layer_dates.csv) · [配对相关](matched_correlation.csv) · [配对路径及暴露](matched_path_stats.csv) · [配对风险](matched_dynamic_risk.csv) · [配对条件](matched_condition.csv) · [配对条件相关](matched_condition_correlation.csv) · [配对条件风险](matched_condition_risk.csv) |
| 债券同期 | [债券同期条件及方差](bond_synchronized.csv) · [同期回撤归因](bond_synchronized_drawdown.csv) |
| 验证 | [底层市值验证](ledger_market_value_checks.csv) · [逐日残差](ledger_residual_summary.csv) · [运行参数和输入、结果哈希](manifest.json) · [冻结保护](protected_files.json) · [测试日志](test_results.txt) · [运行日志](run.log) · [发布文件哈希](release_manifest.json) |

`actual_risk` 的 `bottom_economic` 包含债券分红在债券项里，`bottom_detailed` 将确认应收单列。模块层包含各自费用，底层另列费用，取任一个层次合计。股票共振和风格差的分解见 `equity_exposure_style_diagnostic`。`pnl_execution_clock_by_module` 的 `old/new` 分别为 ETF 开盘前/后或理论收盘前/后，费用放在 `new` 项。带符号的风险相对份额可小于零或大于 1。阶段相关只取该阶段完整有效的每日区间，首尾切换日损益可在两个阶段各记相关子段。风险缩放表中的 `known_through` 是最新实际用于参数的前日标签，前 120 个会话的倍率为空。

[底层相关矩阵](charts/01_asset_correlations.png) · [滚动股债相关](charts/02_rolling_equity_bond.png) · [资本与方差份额](charts/03_capital_and_risk_weights.png) · [滚动风险贡献](charts/04_rolling_actual_risk.png) · [债券下跌保护](charts/05_bond_on_equity_down_days.png) · [最大回撤损益](charts/06_drawdown_attribution.png) · [等风险](charts/07_equal_risk_diagnostics.png)

[报告](../../../05-第五阶段/5.4-整体资产组合/5.4.3/5.4.3风险贡献与分散化研究报告.md) · [复跑命令](../../stage5/portfolio_risk/README.md)
