# 6.3.5-B1 数表与复现

| 类别 | 文件 |
| --- | --- |
| 场景、证据与参数 | [场景矩阵](scenario_matrix.csv) · [全部工具、报价、费用与授权参数](scenario_inputs.json) |
| 结果及现金 | [方法比较](method_comparison.csv) · [逐腿票据和费用](asset_plan_details.csv) · [预算/费率敏感性](sensitivity.csv) |
| 优化与权衡 | [独立枚举](complete_enum_audit.csv) · [P1–P5及替代误差目标](selected_tradeoffs.csv) · [非支配集合](pareto_frontier.csv) |
| 安全、运行与测试 | [故障注入](failure_checks.csv) · [正常场景异常](unexpected_failures.csv) · [测试日志](test_results.txt) · [运行日志](run.log) · [文件清单](manifest.json) · [冻结哈希](frozen_hashes.csv) |

金额的精确分数以 `分子/分母` 保存。转成数值展示时应保留模型精度，原表未按人民币分进行模拟结算舍入。权重比例为 0–1（L1 最高可达 2），费用和现金为元。空列表示无定义或无可信值，投资工具的“条件”是实验参与许可、账户状态保持未核。没有实际订单或成交记录。CSV 使用 UTF-8 BOM。

从仓库 `project/` 运行。此次使用 Python 3.12.0、NumPy 2.5.5、SciPy 1.18.1。已有同版本通常直接可复现；本机使用既有研究依赖路径。输出到新目录，并按 `manifest.json` 比对结果哈希。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$replay = Join-Path ([IO.Path]::GetTempPath()) 'portfolio-maintenance-B1-replay'
python -m stage6.portfolio_maintenance.b1.run --output $replay
python -m unittest -v stage6.portfolio_maintenance.b1.test_b1 stage6.portfolio_maintenance.test_maintenance
```

[研究入口](../../../../06-第六阶段/6.3.5-B1/README.md)
