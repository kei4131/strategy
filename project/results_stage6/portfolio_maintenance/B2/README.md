# 6.3.5-B2 合成结果及复现

从仓库根目录使用 Python 3.12 和可导入 NumPy、SciPy 的项目环境。组合合同回归在 Windows 需要可用的 Asia/Shanghai 时区数据库。历次研究依赖见其原入口。

```powershell
$out = Join-Path $env:TEMP ("maintenance-b2-" + [guid]::NewGuid().ToString("N"))
python -B -X utf8 -m project.stage6.portfolio_maintenance.b2.run --output $out
$env:PYTHONPATH = "$PWD/project;$PWD/project/stage5;$PWD/project/stage6/portfolio_feasibility"
python -B -X utf8 -m unittest -v project.stage6.portfolio_maintenance.b2.test_b2 project.stage6.portfolio_maintenance.test_maintenance project.stage6.portfolio_maintenance.b1.test_b1 project.stage5.portfolio_contract.tests.test_portfolio_contract project.stage6.portfolio_feasibility.test_portfolio
```

| 文件 | 内容 |
| --- | --- |
| [scenario_matrix.csv](scenario_matrix.csv) | 26 个预登记场景的期初与期末关键值，预期结果与实测值可对照。 |
| [registered_events.jsonl](registered_events.jsonl) | 每个场景的初始资金、报价及费率条件、原始事件顺序和故障点。 |
| [event_ledger.csv](event_ledger.csv) | 每个事件处理后资金、授权占用、份额、订单及结算状态。 |
| [conservation.csv](conservation.csv) | 已应用事件的两端经济价值、预期经济变化、金额和各工具份额残差。 |
| [exceptions.csv](exceptions.csv) | 重复、非法、待补证、冲突、入账后仍待核对或程序故障的报文证据。 |
| [pressure_replay.csv](pressure_replay.csv) | 固定种子 63502 合法状态生成、独立金额和份额预期及重放检查。 |
| [commissions.csv](commissions.csv) · [rounding.csv](rounding.csv) | 两种模拟计费归集、外部费用证据以及合成舍入对照。 |
| [frozen_check.csv](frozen_check.csv) · [manifest.json](manifest.json) | 27 项冻结校验、研究输入及确定性结果的 SHA-256。 |
| [run.log](run.log) · [test_results.txt](test_results.txt) · [reproduction.txt](reproduction.txt) | 实际运行、单元与回归及独立重跑记录。 |

文字说明见 [正式报告](../../../../06-第六阶段/6.3.5-B2/6.3.5-B2综合研究报告.md) 和 [状态迁移合同](../../../../06-第六阶段/6.3.5-B2/状态迁移与资金合同.md)。结果路径只接收空目录运行，避免覆盖已交付记录。
