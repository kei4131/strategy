# D6-R1 运行与独立复核

[报告与归档](../../../../06-第六阶段/6.3.5-D6-R1/README.md)

| 证据 | 内容 |
| --- | --- |
| [前后对照](comparison.csv) · [修正绩效](performance.csv) | 原 D6 固定矩阵与 R1，保留原安全值定义及分层报告 |
| [费用最小复现](fee_counterexample.csv) · [预检票据](fee_counterexample_checks.csv) · [完整费用检查](fee_checks.csv.gz) | 四阶段及独立例外授权 |
| [等待最小复现](wait_counterexample.csv) · [逐会话时序](wait_timeline.csv.gz) | Gate 注入和自然路径分开 |
| [成交与状态事件](events.csv) · [逐日账本](daily_share_ledger.csv.gz) · [需求](demands.csv) · [累计费用](demand_costs.csv) | 研究账户、批准范围、预开盘来源、支出及实际结果 |
| [辅助求解](solver_cases.csv) · [外部事实](external_confirmation.csv) | 独立枚举和 B2 确认隔离 |
| [规则与独立例外许可](policies_and_grants.csv) · [逐规则验收](audit_summary.csv) · [违反定位](audit_flags.csv) | 通过、违反、缺证据、不适用在不同字段 |
| [测试日志](tests.txt) · [两轮及独立复算](verification.txt) · [输入及输出哈希](manifest.json) · [冻结核验](frozen.csv) | 确定性重跑、依赖、27 冻结文件 |

从仓库根目录运行。每轮输出用空目录。
```powershell
$env:PYTHONPATH = "$PWD;$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -X utf8 -m project.stage6.portfolio_maintenance.d6r1.run --output out-d6-r1-a
python -X utf8 -m project.stage6.portfolio_maintenance.d6r1.run --output out-d6-r1-b
python -X utf8 project/results_stage6/portfolio_maintenance/D6-R1/verify.py --results out-d6-r1-a
```
原回归模块见 [D6复现入口](../D6/README.md)，新增模块为 `project.stage6.portfolio_maintenance.d6r1.test_r1`。
