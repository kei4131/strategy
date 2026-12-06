# 6.3.2-A 结果索引

2026-12-06。有限调查，冻结行情至2026-12-04；不含新组合回测、资产最优排名或实际交易指令。

| 文件 | 用途 |
| --- | --- |
| `candidate_assets.csv` | 16类/子类候选与数据、风险、来源；全部“仅研究”或既有研究标的 |
| `tool_constraints.csv` | 10类工具的费用、单位、结算及规则层级 |
| `data_inventory.csv` | 8条既有市场序列的日期、有效行与异常行 |
| `basic_metrics.csv` | 3只ETF同区间carry经济收益的基本收益风险 |
| `same_period_correlations.csv` | 3只ETF的strict配对相关系数 |
| `one_lot_examples.csv` | 4只ETF × 4个人工本金的一手预算 |
| `input_manifest.json` | 数据相对路径、SHA-256、依赖版本与口径 |
| `size_audit.json` | 仓库只读磁盘及Git对象审计 |
| `test_results.txt`、`run.log` | 实际运行记录 |

[报告](../../../06-第六阶段/6.3.2-A/6.3.2-A候选资产与投资工具基础研究.md) · [运行源码](../../stage6/asset_foundation/README.md)
