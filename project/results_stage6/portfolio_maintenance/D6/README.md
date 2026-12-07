# D6 结果、代码与复现

[报告](../../../../06-第六阶段/6.3.5-D/D6综合研究报告.md) · [预登记](../../../../06-第六阶段/6.3.5-D/实验预登记.md) · [制度草案](../../../../06-第六阶段/6.3.5-D/制度合同与待决策.md) · [代码](../../../stage6/portfolio_maintenance/d6/)

| 输出 | 审阅用途 |
| --- | --- |
| [scenario_matrix](scenario_matrix.csv) · [performance](performance.csv) · [pareto](pareto.csv) | 逐路径参数、条件证据层及绩效。常规合法方案发现率使用计划会话／尝试会话，不重复计数一日内的多个订单。同一资金流与工具组在共同 5pp 诊断下比较配置、偏差、成本、现金及成交 |
| [tool_cases](tool_cases.csv) · [risk_diagnostics](risk_diagnostics.csv) · [mechanism_cases](mechanism_cases.csv) | 八阶段及工具异常、警示频率、临界等号、等待和改善规则、四资产风险诊断 |
| [逐日账本](daily_share_ledger.csv.gz) · [成交及异常](execution_events.csv) · [维护需求](maintenance_demands.csv) · [全需求费用](demand_costs.csv) · [逐笔费用分母](ticket_cost_denominators.csv) | 逐时核对、估计与实际费用、份额及资金结算，CSV 精确金额可使用分子/分母 |
| [B2对照](b2_checks.csv) · [事件](b2_events.csv) · [异常](b2_exceptions.csv) · [额外合成验证](supplement.csv) | 合成场外、混合、部分成交、取消、迟报和异常执行 |
| [数据例外](data_exceptions.csv) · [冻结核验](frozen_check.csv) · [输入与产出指纹](manifest.json) | 价格输入、代码、环境与哈希 |
| [运行](run.log) · [测试](test_results.txt) · [两轮复现及独立查账](reproduction.txt) | 实际运行证据 |

从仓库根目录设定模块路径，使用 manifest 对应版本，在独立空目录运行。

```powershell
$env:PYTHONPATH = "$PWD;$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -X utf8 -m project.stage6.portfolio_maintenance.d6.run --output out-d6-a
python -X utf8 -m project.stage6.portfolio_maintenance.d6.run --output out-d6-b
python -X utf8 project/results_stage6/portfolio_maintenance/D6/supplement.py out-d6-supplement.csv
python -X utf8 project/results_stage6/portfolio_maintenance/D6/verify_d6.py --results out-d6-a --ticket-costs out-d6-ticket-costs.csv
python -X utf8 -m unittest -v project.stage6.portfolio_maintenance.d6.test_d6 project.stage6.portfolio_maintenance.c3b.test_c3b project.stage6.portfolio_maintenance.c3a.test_c3a project.stage6.portfolio_maintenance.c2.test_c2 project.stage6.portfolio_maintenance.c1.test_c1 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.b2.test_b2 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

比较两轮目录中的同名 SHA-256。正式账本使用开盘及收盘，在收盘信号后才处理下一合法开盘，并由已归档公司行动对齐份额及现金。

逐笔授权分母对常规买单使用决策日可用与本次锁定余额，对主动需求使用初始批准的名义总成交额。另列实际成交额和组合经济价值口径。
