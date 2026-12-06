# 6.3.3-B 输出

| 文件 | 用途 |
| --- | --- |
| [组合级矩阵](portfolios.csv.gz) | 含核心情景、敏感性及 5 个百分点误差限制下的费用和现金实验 |
| [资产与工具明细](holdings.csv.gz) | 依据 scenario_id 关联组合表 |
| [资金维护汇总](maintenance.csv) · [逐笔情景](maintenance_steps.csv.gz) | 初始持仓、逐批资金、维护方法、结果和现金对账 |
| [工具与证据](tool_evidence.csv) | 价格来源、规则、证据及核验缺口 |
| [历史风险子样本](historical_risk.csv) · [前序配对证据](prior_pair_evidence.csv) | 同源可比静态风险与保留的探索性关联 |
| [参数与哈希](manifest.json) · [运行日志](run.log) · [测试及独立核对](validation.txt) | 冻结输入、代码、结果与运行证据 |

[报告](../../../06-第六阶段/6.3.3-B/6.3.3-B本金与资产配置能力研究报告.md) · [字段和复现](../../stage6/portfolio_feasibility/README.md)
