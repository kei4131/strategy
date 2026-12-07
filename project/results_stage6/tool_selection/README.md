# 6.3.4-D 可查结果与复现

| 项目 | 数表 |
| --- | --- |
| 候选库、来源和研究暂停 | [工具候选](tool_candidates.csv) · [产品来源](product_sources.csv) · [研究准入状态](branch_admission.csv) |
| 八阶段及费用 | [四渠道汇总](stage_channel_summary.csv) · [逐腿金额](stage_asset_details.csv) · [纯费用情景](fee_sensitivity.csv) · [冻结报价及成交量原单位](market_point_and_volume.csv) |
| 中期国债和现金 | [共同区间绩效](core_bond_controls.csv) · [实际风险贡献](core_risk_contributions.csv) · [股债同跌](core_joint_stress.csv) · [已验证跨期桥接](core_verified_bridges.csv) |
| 短期政金债 | [官方年度对账](short_annual_audit.csv) · [混合年度端点诊断](short_mixed_annual_endpoints.csv) |
| 宽基、黄金、海外及轮动 | [扩展证据](extension_cross_checks.csv) · [轮动穿透](rotation_exposure.csv) |
| 验证 | [运行日志](run.log) · [测试日志](test_results.txt) · [输入输出哈希](manifest.json) |

## 复现

从 `project/` 执行。依赖 B1-R1 经审查的合法原始缓存和相同标准化版本，入口会独立验证哈希，网络请求不参与复算。已有缓存不可用时，产品证据和公开数表仍可查，历史部分不能精确重新构造。运行到新目录再按 `manifest.json` 对账。百分比列为小数，配置误差列显式注明百分点。

```powershell
$docs = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex'
$cache = Join-Path $docs 'multi-asset-b1-local'
$replay = Join-Path ([IO.Path]::GetTempPath()) 'tool-selection-D-replay'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -m stage6.tool_selection.run --cache $cache --output $replay
python -m unittest -v stage6.tool_selection.test_selection
```

费用数表为名义毛收益零，便于隔离费率。阶段表与费用表按产品、总本金和目标金额关联。所有实际个人渠道未知。输出未保存新的私有行情、个人账户、持仓及交易日志。
