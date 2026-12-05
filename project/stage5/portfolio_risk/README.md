# 5.4.3 复现说明

从仓库的 `project` 目录执行。已交付的 5.4.2 数表和冻结行情是只读输入，不需要联网下载历史行情。只往新空目录写入结果。旧项目依赖之外，本阶段秩相关使用 SciPy。

```powershell
python -m pip install -r requirements.txt scipy
$target = "$env:TEMP/strategy-5.4.3-replay"
python -B -m stage5.portfolio_risk.run --preregistration 715ae0bdb0142adcd1fd07e27170ba7d97ea750b --out $target
python -B -m stage5.portfolio_risk.charts $target
$env:PYTHONPATH = "$PWD/stage5"
python -B -m unittest discover -s stage5/portfolio_risk/tests -v
```

`pnl.py` 读取冻结账本、复算底层分时损益和真实端点资产收益。`stats.py` 计算协方差、条件、滚动及等风险诊断。`phases.py` 处理首笔入场、持仓阶段、关键阶段剔除、风格和总权益归因、最大回撤分解。`run.py` 固定各分析前置条件并生成数表。`charts.py` 从数表独立重新画图。历史回归按结果日志分别发现 12 个已有测试目录。

[结果索引](../../results_stage5/portfolio_risk/README.md)
