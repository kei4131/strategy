# C3-B 结果与复现

[综合报告](../../../../06-第六阶段/6.3.5-C3-B/6.3.5-C3-B综合研究报告.md) · [预登记](../../../../06-第六阶段/6.3.5-C3-B/实验预登记.md)

| 入口 | 内容 |
| --- | --- |
| [前置桥接](b0_comparison.csv) / [公开运行日志](run.log) | 同两条旧 F/G 路径的预审、卖出、费用和超限对比 |
| [场景矩阵](scenario_matrix.csv) / [绩效](performance.csv) / [工具适配](tool_fit.csv) / [非支配](pareto.csv) | 53 条历史及条件对照；首日枚举；同合同成本、偏差、实成交、自由现金四维。连续理论列只作静态对照 |
| [逐日原价份额账本](daily_share_ledger.csv.gz) / [活动与成交事件](execution_events.csv) / [维护需求](maintenance_demands.csv) | 资产份额及经济价值、真实做法的模拟、每次费用、授权、结算及终止；CSV 分隔，精确分数列允许 `分子/分母` 格式 |
| [市场窗口](market_regimes.csv) / [窗口表现](regime_observations.csv) / [行情例外](data_exceptions.csv) | 预先固定的市场定义，停牌日估值沿用已知前价，相关开盘资格按案例 |
| [B2 状态复放](b2_events.csv) / [异常](b2_exceptions.csv) / [等价性](b2_equivalence.csv) | 单事件验证，场外和混合合成、无法确定或部分成交等不当作正式历史成交 |
| [哈希及环境](manifest.json) / [冻结保护](frozen_check.csv) / [回归](test_results.txt) / [独立复算和复现日志](reproduction.txt) | 16 个自动运行文件与 manifest 一起复现，审核文件另外归档 |

从仓库根目录运行，使用 Python 3.10+、pandas、NumPy、SciPy。实验所用精确版本见 manifest。PowerShell 可设置以下路径，输出位置必须为空目录。

```powershell
$env:PYTHONPATH = "$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -X utf8 -m project.stage6.portfolio_maintenance.c3b.run --output out-c3b-a
python -X utf8 -m project.stage6.portfolio_maintenance.c3b.run --output out-c3b-b
python -X utf8 project/results_stage6/portfolio_maintenance/C3-B/verify_outputs.py --results out-c3b-a
python -X utf8 -m unittest -v project.stage6.portfolio_maintenance.c3b.test_c3b project.stage6.portfolio_maintenance.c3a.test_c3a project.stage6.portfolio_maintenance.c2.test_c2 project.stage6.portfolio_maintenance.c1.test_c1 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.b2.test_b2 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

如需仅执行前置闸门，使用同一实验入口附 `--b0-only`，仍使用独立空输出目录。历史样本、冻结指纹与当前的主策略取向不因实验选择改变。
