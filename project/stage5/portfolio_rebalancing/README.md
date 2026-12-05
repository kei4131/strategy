# 5.4.4 源码与复跑

在仓库的 `project` 目录运行。输入为原冻结快照及已提交的 5.4.2、5.4.3 数表。数值计算、图表绘制均可离线执行。

```powershell
python -m pip install -r requirements.txt scipy
$target = "$env:TEMP/strategy-5.4.4-replay"
python -B -m stage5.portfolio_rebalancing.run --preregistration 62660084598f49098a7dc6071d3b689e617592b1 --out $target
python -B -m stage5.portfolio_rebalancing.charts $target
$env:PYTHONPATH = "$PWD/stage5"
python -B -m unittest discover -s stage5/portfolio_rebalancing/tests -v
```

输出目录须为空。原有测试按结果日志逐目录发现。旧历史测试依赖按各阶段说明安装。本阶段未接入券商。

- `inputs.py` 读取并校验两个旧研究层、冻结订单、原始与调整价、拆分和 511010 分红时钟。
- `allocator.py` 求理想自融资调拨、整数候选联合误差最小值和买入预算。
- `ledger.py` 处理独立模块、现金单位化、成交先后、费用、停牌及公司行动。保守情景限制当日新买权益份额同场卖出。
- `analysis.py` 计算指标、风险贡献、退回资金流后的投资损益，并用独立 Decimal 账本重放成交。
- `run.py` 执行固定场景，保存序号、数据、账户流水、对照和清单。`charts.py` 只读数表绘图。

逐日精确值存 NPZ。读取示例从 `project` 根目录运行：

```powershell
python -c "from stage5.portfolio_rebalancing.run import daily_decode; print(daily_decode('results_stage5/portfolio_rebalancing/daily_lot_30000.npz','integer_30000_C_R4_5_min_error').tail())"
```

`daily_decode` 返回以日期为索引的 Pandas 表，可用 `.to_csv(...)` 导出。具体分块由 [结果目录](../../results_stage5/portfolio_rebalancing/README.md) 的案例索引定位。
