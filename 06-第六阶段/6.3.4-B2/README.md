# 6.3.4-B2 结果与复现

**已交付，等待 GPT 独立正式审查。** B3、C、D 尚未启动。

[研究报告](6.3.4-B2基础组合与资产边际贡献研究报告.md) · [简明报告](简明研究报告.md) · [正式预登记](正式预登记.md) · [参数与实验清单](参数与实验清单.json) · [原始任务](../历史档案/6.3.4-B2原始任务.md) · [公开结果](../../project/results_stage6/portfolio_marginal/) · [源码](../../project/stage6/portfolio_marginal/)

## 复用清单

| 前序成果及版本 | 本轮复用范围 |
| --- | --- |
| [B1-R1 数据审计](../6.3.4-B1/6.3.4-B1-R1修正记录.md)，提交 `127e9923` | 全量检查 58 输入、92 私有输出、B1 源码及依赖、公开审计表。理论股债、黄金条件、海外时钟和经济收益行动依原证据分层 |
| [5.4.2 成果与清单](../../project/results_stage5/portfolio_base/)，版本 `stage5.4.2-v1`，公开账本归档 `cc2ce75e` | 原 `etf_main` A/B/C/D/E 整组复用。R0、S5_B、R2、S5_D、R4 对应五组。新 R1/R3 和同配置静态控制复用 A 的红利和国债、C 的冻结轮动袖套及原历史开盘/结算契约。新增成长静态袖套适配，不重跑冻结信号 |
| [5.4.3 风险](../../project/results_stage5/portfolio_risk/) · [5.4.4 现实执行](../../project/results_stage5/portfolio_rebalancing/) · [5.4.5 压力](../../project/results_stage5/portfolio_stress/) | 5.4.3 的逐期归因原则、5.4.4 的资金与可交易状态边界及 5.4.5 的历史压力范围作为背景；未重复旧情景 |
| [5.1 本金](../../project/results_stage5/capital/) · [5.2 机制](../../project/results_stage5/mechanism/) · [5.3 时间与执行](../../project/results_stage5/execution/) | 保留原本金、经济机制、事件集中和执行历史结论，限定本轮为简单边际研究，无对应大规模复跑 |
| [6.3.2-B2 工具与年度审计](../../project/results_stage6/asset_research_b2/) · [6.3.3-B 可行性](../../project/results_stage6/portfolio_feasibility/) | 007364 官方年度对账和代表性工具的历史报价与渠道约束。可行性引用原约束，不使用尚未修复的维护函数 |
| [6.3.4-A 架构](../6.3.4-A/) | 复用组合族、功能定位和可控替换思路。权重由本次授权与预登记固定 |

## 复现

原始输入与每日路径含外部数据。请在已有 B1-R1 快照的同一台机器运行，或以清单核验合法取得的数据；不匹配应停止。Python 依赖及版本见 manifest。全部输出写到空目录，以免误读先前成功文件或覆盖结果。

```powershell
# 从 project/ 运行。以原缓存位置及新输出位置为准。
$docs = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex'
$cache = Join-Path $docs 'multi-asset-b1-local'
$target = Join-Path $docs 'portfolio-marginal-b2-replay'
python -m stage6.portfolio_marginal.run --cache "$cache" --raw "$cache/r1-standardized" --private "$target/private" --public "$target/summary"
$env:B2_TEST_SUMMARY = "$target/summary"
python -m unittest stage6.portfolio_marginal.test_portfolio_marginal -v
```

回归 5.4.1-B/5.4.2 时把项目 `stage5/` 加至 PYTHONPATH。B1 测试需要审计清单记录的 `exchange-calendars` 及旧缓存路径。完整命令和运行结果在 [运行日志](../../project/results_stage6/portfolio_marginal/run.log) 与 [测试](../../project/results_stage6/portfolio_marginal/test_results.txt)。

`performance.csv` 保留预登记别名， `experiment_aliases.csv` 指定实际计算 ID。年度收益、风险与私有路径使用对应 canonical ID。收益与波动、回撤、权重、成本率均为小数。汇总换手以全期买卖名义金额除各期初净值后相加，期初交易纳入，费用为人民币。最大回撤持续期使用该次最深回撤的峰至回到峰或样本截尾日期。股债工具路径的首日开盘至收盘进入收益；相关与协方差表要求端点配对，因此不添加期初建仓收益。日历年化、日/周固定因子及部分年度详见预登记。风格、股债、黄金和 ETF 不共用跨层收益排名。

私有文件按组合族存储完整净值、估值端点、权重市值与分项损益。L4 还有逐笔交易与行动日志。三个跨市场文件含双方起止估值标签和时间、汇率时钟、跨度差异与收益。公开仓库保留 `manifest.json` 中私有文件哈希，用于合法数据环境的复算核对。
