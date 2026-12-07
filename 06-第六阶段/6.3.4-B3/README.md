# 6.3.4-B3 研究交付与复现

**B3 已交付，待 GPT 独立正式审查。B1、B2、B3 均已交付，待 B 阶段整体综合审查。** C、D 尚未启动。

[完整研究报告](6.3.4-B3配置结构稳健性及综合评价研究报告.md) · [简明报告](简明研究报告.md) · [正式预登记](正式预登记.md) · [参数与配对](参数与配对.json) · [B2勘误](B2指标与复算记录勘误.md) · [候选结构卡及 C 输入](候选配置结构与C阶段输入.md) · [B阶段综合报告草案](6.3.4-B整体综合研究报告草案.md)

## 复用的原始成果

| 阶段及口径 | 本轮用法 |
| --- | --- |
| [B1-R1](../6.3.4-B1/6.3.4-B1-R1修正记录.md)，`127e9923` | 验证数据输入、私有输出、公开审计和依赖哈希；直接复用国内经济层、黄金、交易日及海外时点定性限制。 |
| [B2](../6.3.4-B2/README.md)，`03f2df6`，预登记 `da92ca7` | 复用 98 条规范路径及 109 代表 ID、443 行原配对的背景。M1/M2、黄金和 R0–R4 的源路径与哈希逐条保留。 |
| [5.1 本金](../../project/results_stage5/capital/)及 [6.3.3-B](../../project/results_stage6/portfolio_feasibility/) | 代表本金点、历史点价、场内/混合渠道、费用与配置误差引用原 T2/T3/T6/T7，优先用结构化证据。 |
| [5.2、5.2-B](../../project/results_stage5/mechanism/) · [机制补充](../../project/results_stage5/mechanism_supplement/) | 继承长期机制证据有限的判断。本轮只检验组合内边际结果。 |
| [5.3](../../project/results_stage5/execution/) · [5.3-B](../../project/results_stage5/execution_supplement/) | 旧单袖套入场、延迟、部分、漏单或方向错误证据按原手续费、资本和时间口径引用。 |
| [5.4.2](../../project/results_stage5/portfolio_base/) · [5.4.3](../../project/results_stage5/portfolio_risk/) | 冻结全路径与原动态初始模块、逐期实际损益归因原则。B2 R0/R2/R4 对应 A/C/E，另外保留 B/D。 |
| [5.4.4](../../project/results_stage5/portfolio_rebalancing/) · [5.4.5](../../project/results_stage5/portfolio_stress/) · [5.4.6](../../05-第五阶段/5.4-整体资产组合/README.md) | 引用实际整数手模拟、资金维护、成本、压力和存在的未完成订单边界。A/C/E 的预算映射可以比较，外层机制不同的结果保留原案例 ID 与假设。 |
| [6.3.2现金与债券](../../project/results_stage6/cash_bond/) · [6.3.4-A](../6.3.4-A/) | 复用已存 5 年中债曲线、资产功能证据等级和工具限制，评估结构的简化扩展能力。 |

## 输出口径与路径

- [公开结果目录](../../project/results_stage6/portfolio_robustness/)。`pair_audit` 保存双方端点/掩码哈希和准入状态。`corrected_indicators` 修复描述性指标。HHI 为市值权重平方和；等效数量先按每期 HHI 取倒数再平均。最长水下以日历日和会话分别取最长，可能对应不同事件。
- `fixed_periods` 的自然年度与固定三段区分。`reinitialized_periods` 可同一时期比较重新入场与原漂移状态。收益差列为候选减基准，回撤差大于零表示改善。风险贡献以实际逐期损益与组合收益计算，负贡献保留。收益、权重与风险比例用小数。
- `rotation_phases` 的删段值仅为贡献代数，`gold_concentration` 同理。逐个滚动窗口、逐窗资产相关和水下事件明细在本地私有目录，公开清单可核对。完整原 B2 私有路径仍在 B2 原目录，不再复制一份。
- [可审阅图表](../../project/results_stage6/portfolio_robustness/robustness_comparisons.png) · [独立检查](../../project/results_stage6/portfolio_robustness/independent_checks.csv) · [运行记录](../../project/results_stage6/portfolio_robustness/run.log) · [测试](../../project/results_stage6/portfolio_robustness/test_results.txt) · [版本哈希](../../project/results_stage6/portfolio_robustness/manifest.json)

## 复现

从 `project/` 运行，Python 依赖版本见清单。必须使用 B1-R1 与 B2 评审对应的缓存和私有输出。B3 为本地只读继承，热启动前输入不一致会停止。

```powershell
$work = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex'
$cache = Join-Path $work 'multi-asset-b1-local'
$b2 = Join-Path $work 'portfolio-marginal-b2-local/final-private'
$b3 = Join-Path $work 'portfolio-robustness-b3-replay'
python -m stage6.portfolio_robustness.run --cache "$cache" --b1 "$cache/r1-standardized" --b2 "$b2" --public "$b3/summary" --private "$b3/private"
$env:B3_TEST_SUMMARY = "$b3/summary"
python -m unittest stage6.portfolio_robustness.test_robustness -v
```

[源码](../../project/stage6/portfolio_robustness/) · [原始授权](../历史档案/6.3.4-B3原始任务.md)
