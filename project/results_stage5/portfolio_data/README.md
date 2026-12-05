# 5.4.1 数据和审计结果

[研究报告](../../../05-第五阶段/5.4-整体资产组合/5.4.1资产定义与数据来源研究报告.md) · [审计说明](../../../05-第五阶段/5.4-整体资产组合/5.4.1数据质量审计报告.md) · [接口规范](../../../05-第五阶段/5.4-整体资产组合/5.4.1统一数据口径规范.md)

| 文件 | 用途 |
| --- | --- |
| [候选资产](candidate_assets.csv) | 资产角色、标识、成立及上市、费率与限制。代码作为字符串读取。 |
| [覆盖](coverage.csv) · [共同日期](common_intervals.csv) | 有效范围、缺失比例、最大连续缺口、日期清单。计算日历是既有交易所日历；对于场外和银行间属于对齐诊断。 |
| [公司行动](cash_action_checks.csv) · [价格跳变](price_jump_review.csv) · [财富指数诊断](bond_index_quality.csv) | 除息、到账与证据级别，原始、现金调整和后复权对照。 |
| [价格交叉检查](quote_crosscheck.csv) · [缺口及差异明细](data_issues.csv) · [流动性](liquidity_check.csv) | 可观察交易日条件、两供应商报价和成交量差、成交额分布。 |
| [规范化行情及净值](market/) | 新增纯债市场原始日线、净值、股息和财富/全价诊断。没有组合收益。 |
| [来源获取日志](inputs/source_attempts.json) · [原始数据快照](inputs/source_payloads.zip) · [冻结清单](frozen_inputs.csv) · [审计清单](data_audit_manifest.json) | 时间、请求参数、响应状态、原始和派生的 SHA-256。公告文件以原始链接与抓取记录引用。 |
| [运行日志](run.log) · [测试日志](test_results.txt) | 审计和回归验证。 |

[审计代码和命令](../../stage5/portfolio_data/README.md)
