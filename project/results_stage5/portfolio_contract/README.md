# 5.4.1-B 审计结果与样例

研究和模拟专用。行情冻结 2026-12-04。本阶段程序生成数据审计和验证样例。

| 文件 | 内容 |
| --- | --- |
| [research_ranges.csv](research_ranges.csv) | A 旧区间、B 新的公告支持区间及理论、备用边界。 |
| [notice_recheck.csv](notice_recheck.csv) · [evidence_request_log.json](evidence_request_log.json) | 原公告 URL、原文件名、原件哈希、实际下载时间、解析结果、付款与现金可得性。原 PDF 可通过官方链接重新下载并按哈希核对。 |
| [stage_a_recheck.csv](stage_a_recheck.csv) · [protected_files.json](protected_files.json) | 冻结 A 复跑、来源指纹、关键计数及 Git 文件保护。 |
| [calendar_boundaries.csv](calendar_boundaries.csv) · [bank_extra_observations.csv](bank_extra_observations.csv) | 两个停牌窗口的真实历史观察，市场日历差异。 |
| [field_dictionary.csv](field_dictionary.csv) · [contract_examples.json](contract_examples.json) · [availability_demo.csv](availability_demo.csv) | 字段字典、规范三表、合成 NAV 公布时点情景。 |
| [example_portfolio_weights.csv](example_portfolio_weights.csv) · [example_module_reconciliation.csv](example_module_reconciliation.csv) · [example_consolidated_positions.csv](example_consolidated_positions.csv) | 构造的权重、模块净值、证券市值与合并暴露。 |
| [manifest.json](manifest.json) · [release_manifest.json](release_manifest.json) · [run.log](run.log) · [test_results.txt](test_results.txt) | 审计及发布数据指纹、依赖、运行和实际测试。 |

[阶段总报告](../../../05-第五阶段/5.4-整体资产组合/5.4.1-B/5.4.1-B补充研究报告.md) · [代码复现](../../stage5/portfolio_contract/README.md)
