# 5.4.1 资产行情审计

在仓库的 project 目录使用 Python、Pandas、NumPy、lxml 以及既有项目模块。输入是随结果保存的原始响应快照，审计命令可离线运行。

```powershell
python -B -m stage5.portfolio_data --inputs results_stage5/portfolio_data/inputs --output results_stage5/portfolio_data-rerun
python -B -m unittest discover -s stage5/portfolio_data/tests -v
```

输出目录须为空。sources.py 负责解析和验证哈希，contract.py 负责日期、估值与可交易性的接口校验，audit.py 汇总范围、动作证据与报价差异。该目录没有组合回测引擎。
