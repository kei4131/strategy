# 6.3.5-C1 结果与复现

从仓库根目录使用可导入 pandas、NumPy、SciPy 的项目 Python；组合合同在 Windows 如缺时区数据库需安装 tzdata。写入独立空目录。

```powershell
$out = Join-Path $env:TEMP ("maintenance-c1-" + [guid]::NewGuid().ToString("N"))
python -B -X utf8 -m project.stage6.portfolio_maintenance.c1.run --output $out
$env:PYTHONPATH = "$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -B -X utf8 -m unittest -v project.stage6.portfolio_maintenance.c1.test_c1 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.b2.test_b2 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

- [场景矩阵](scenario_matrix.csv) · [逐次外部流](cash_flow_events.csv) · [总体指标](performance.csv)
- [逐期账本](daily_paths.csv.gz) · [维护及操作明细](maintenance_events.csv) · [异常及截尾](execution_exceptions.csv)
- [数据准入](data_admission.csv) · [时间轴审计](timeline_audit.csv) · [桥接核验](return_bridges.csv)
- [事后环境](market_regimes.csv) · [非重叠环境细表](regime_observations.csv) · [规模等价](scaling.csv) · [B2 等效](b2_equivalence.csv)
- [冻结核验](frozen_check.csv) · [运行日志](run.log) · [实际测试](test_results.txt) · [复现日志](reproduction.txt) · [依赖及哈希](manifest.json)

`performance.csv` 和 `daily_paths.csv.gz` 中的收益、回撤与权重一律为小数。金额为元。历史与合成根据 `layer` 隔离。较大的逐期表保留可确定性复现的 gzip 单文件输出。 [研究报告](../../../../06-第六阶段/6.3.5-C1/6.3.5-C1综合研究报告.md) · [指标与方法](../../../../06-第六阶段/6.3.5-C1/资金估值与方法合同.md)
