# C2 研究输出

在仓库根目录使用可导入 pandas、NumPy、SciPy 的项目 Python，目标结果路径必须为空。

```powershell
$out=Join-Path $env:TEMP ("maintenance-c2-" + [guid]::NewGuid().ToString("N"))
python -B -X utf8 -m project.stage6.portfolio_maintenance.c2.run --output $out
$env:PYTHONPATH="$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -B -X utf8 -m unittest -v project.stage6.portfolio_maintenance.c2.test_c2 project.stage6.portfolio_maintenance.c1.test_c1 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.b2.test_b2 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

| 文件 | 内容 |
| --- | --- |
| [performance.csv](performance.csv) · [scenario_matrix.csv](scenario_matrix.csv) | 历史与合成分开标记，含规模、窗口、规则、统一偏差及收益。 |
| [deviation_paths.csv.gz](deviation_paths.csv.gz) · [threshold_episodes.csv](threshold_episodes.csv) | 主历史及合成逐点偏差、内部结构、资金与风险，所有场景统一口径越界。 |
| [intent_events.csv](intent_events.csv) · [wait_events.csv](wait_events.csv) | 授权、执行、买卖及受阻状态，等待、预期现金及截尾。 |
| [pareto.csv](pareto.csv) · [c1_bridge.csv](c1_bridge.csv) | 多目标控制和同轨迹归类，C1 主样本交叉核对。 |
| [market_regimes.csv](market_regimes.csv) · [regime_observations.csv](regime_observations.csv) | 非重叠市场诊断和候选表现。 |
| [data_timeline.csv](data_timeline.csv) · [data_bridges.csv](data_bridges.csv) · [frozen_check.csv](frozen_check.csv) | 行情准入、桥接与冻结。 |
| [manifest.json](manifest.json) · [run.log](run.log) · [test_results.txt](test_results.txt) · [reproduction.txt](reproduction.txt) | 输入、版本、实验、测试及重跑证据。 |

偏差、收益率、资本权重与换手率采用小数。成交、资产及成本诊断为元。 [综合报告](../../../../06-第六阶段/6.3.5-C2/6.3.5-C2综合研究报告.md)
