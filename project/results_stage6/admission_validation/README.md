# 6.3.6-E 数据、验证与复现

从仓库根目录，用 Python 3.12 环境执行。前序 B1 规划器导入 NumPy、SciPy，本轮只调用 R2，不运行MILP。见 manifest 中实际版本。

```powershell
python project/stage6/admission_validation/run.py
python -m unittest discover -s project/stage6/admission_validation -v
python -m unittest discover -s project/stage6/product_verification -v
python -m unittest discover -s project/stage6/institution -v
python -m unittest project.stage6.portfolio_maintenance.b1.test_b1 project.stage6.portfolio_maintenance.d6r1.test_r1 -v
```

`--output`写入单独目录以核对重放。运行直接读取提交的公开净值事实、A和5.4冻结资料，无需联网。需要复核数据获取时可在单独工作拷贝执行 `snapshot_public.py`，只访问预登记的七个备选产品，两方发布渠道的公开响应留存于本地未跟踪目录 `raw/`，Git仅含事实与完整原响应的指纹。发布方以后会修订页面，联网结果不能覆盖冻结证据。

| 交付 | 数表及日志 |
| --- | --- |
| E1 源、费率、净值与早期分红 | [新增数据源及哈希](inputs/public_source_hashes.csv)、[合同费率](fee_contract_versions.csv)、[替代对照](product_alternatives.csv)、[净值对账](product_NAV_controls.csv)、[序列化差异](NAV_point_serialization.csv)、[公告](early_dividends.csv)、[产品迁移](product_migrations.csv) |
| E2 策略预算与风险 | [动态预算](dynamic_budget.csv)、[风险代理](risk_proxy.csv)、[逐日风险](risk_proxy_daily.csv)、[策略权限](permissions.csv) |
| E3 阶段 | [资金贡献](contribution_ledger.csv)、[能力边界](stage_boundaries.csv)、[敏感性](stage_sensitivity.csv)、[时间线](stage_timeline.csv)、[阶段迁移](stage_migration.csv) |
| E4与E5 | [产品权限](product_permissions.csv)、[跨制度反例](joint_priority.csv)、[安全审计注入](audit_injections.csv)、[107项证据映射](clause_evidence.csv) |
| 验收 | [冻结与A指纹](prior_hash_verification.csv)、[重放](reproduction.log)、[manifest](manifest.json)、[E测试](test_results.txt)、[A回归](regression_a.txt)、[前序回归](regression_prior.txt)、[运行](run.log)、[获取记录](acquisition.log) |

[综合研究报告](../../../06-第六阶段/6.3.6-E/6.3.6整体综合研究报告草案.md)

## 执行差异与修正

原始预登记未修改。首次启动缺SciPy，改用已装前序依赖的独立研究环境。首次费用测试对逐批字符串的小数位数约束过强，改以十进制定值逐批核对。6.2初次按包加载时旧测试的本地模块入口不在路径，随后按原模块路径加载。未改前序代码或测试。

资金再投优先只比较名义固定权重内可执行的买入与两腿翻转，可用余额外的预测卖款不能提前使用。历史风险使用511010代理和原账本比例摩擦。华夏年度端点核验有失败，相关统计按预登记降级。逐日监管执行或真实账户不可验证部分保留为待决。阶段历史路径仅评价金额，市场外个人事件用合成样本。
