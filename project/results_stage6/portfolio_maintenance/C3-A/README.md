# 6.3.5-C3-A 数表与复现

在仓库根目录使用包含 pandas、NumPy、SciPy 和时区数据库的项目环境。结果目录为空。

```powershell
$env:PYTHONPATH="$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
$out=Join-Path $env:TEMP ("maintenance-c3a-"+[guid]::NewGuid().ToString("N"))
python -B -X utf8 -m project.stage6.portfolio_maintenance.c3a.run --output $out
python -B -X utf8 -m unittest -v project.stage6.portfolio_maintenance.c3a.test_c3a project.stage6.portfolio_maintenance.c2.test_c2 project.stage6.portfolio_maintenance.c1.test_c1 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.b2.test_b2 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

- [场景](scenario_matrix.csv) · [绩效](performance.csv) · [原始份额逐期账本](share_ledger.csv.gz)
- [交易与结算](transactions.csv) · [等待](wait_events.csv) · [公司行动](corporate_actions.csv) · [不可联合成交日](data_exceptions.csv)
- [前序理想复算](T0_anchors.csv) · [逐层桥接](bridge.csv) · [合成检查](synthetic_controls.csv)
- [B1/B2 等效和结算](b2_equivalence.csv) · [逐事件](b2_events.csv) · [异常边界](b2_exceptions.csv)
- [运行](run.log) · [冻结](frozen_check.csv) · [实际测试](test_results.txt) · [重跑](reproduction.txt) · [版本和哈希](manifest.json)

金额为元，权重和收益为小数，份额保留整数或可复核分数。 [研究报告](../../../../06-第六阶段/6.3.5-C3-A/6.3.5-C3-A综合研究报告.md)
