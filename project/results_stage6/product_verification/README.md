# 6.3.6-A 数表和复现

使用 Python 3.12 标准库。在仓库根目录执行：

```powershell
python project/stage6/product_verification/run.py
python -m unittest discover -s project/stage6/product_verification -v
```

默认直接从已归档的公开事实数据运行，无需联网。以 `--output` 写入独立结果目录可校验重放。若要核查下载和解析，`acquire.py` 从公开URL下载当前响应且不覆盖已有缓存，`export_public_inputs.py` 只导出研究需用的日期、净值、分红和年度字段。网页会变化，重新下载可能产生不同哈希，不应用于覆盖冻结证据。本地 `raw/` 保留完整下载和压缩副本，公共仓库只保存重现所需的事实字段和完整响应原始指纹。

| 文件 | 用法 |
| --- | --- |
| [product_cards.csv](product_cards.csv) 和 [contract_sources.csv](contract_sources.csv) | 产品与份额证据，来源索引及核验版本 |
| [execution_contract.csv](execution_contract.csv) | 产品执行、确认、资金和权限 |
| [nav_audit.csv](nav_audit.csv)、[nav_daily.csv](nav_daily.csv)、[cash_actions.csv](cash_actions.csv) | NAV日频与公司行动，成交或可用日期另核 |
| [official_annual_comparison.csv](official_annual_comparison.csv)、[nav_coverage_exceptions.csv](nav_coverage_exceptions.csv) | 年度对账和估值日异常 |
| [stage_product_matrix.csv](stage_product_matrix.csv)、[additional_cash.csv](additional_cash.csv)、[correction_gap.csv](correction_gap.csv) | 首次建仓、追加钱和代表性纠偏三个条件维度 |
| [fund_fee_cycles.csv](fund_fee_cycles.csv)、[share_class_comparison.csv](share_class_comparison.csv)、[etf_fee_cycles.csv](etf_fee_cycles.csv) | 单批A/C及ETF完整成本，区分持续费用 |
| [fee_crossings.csv](fee_crossings.csv)、[separate_lots.csv](separate_lots.csv) | 费用交叉期限和不同批次 |
| [archived_raw_sources.csv](archived_raw_sources.csv)、[manifest.json](manifest.json) | 公共来源、原始SHA-256和生成物SHA-256 |
| [frozen_verification.csv](frozen_verification.csv)、[run.log](run.log)、[test_results.txt](test_results.txt)、[reproduction.log](reproduction.log) | 冻结核对、两轮重放及实际测试 |

[综合研究报告](../../../06-第六阶段/6.3.6-A/6.3.6-A真实投资产品费用及执行合同核验报告.md)
