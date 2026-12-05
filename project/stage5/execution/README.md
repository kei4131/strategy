# 5.3 长周期、初始入场与执行方式

此模块读取第四阶段冻结行情及 5.2 的本地官方长史缓存。冻结主策略为 `rotation-75-stage3-frozen-v1`，截至 2026-12-04。

在仓库的 `project/` 目录中执行。研究依赖版本见 [实验清单](../../results_stage5/execution/experiment_manifest.json)。

```powershell
python -B -m stage5.execution --output ./results_stage5/execution-rerun
python -B -m unittest discover -s stage5/execution/tests -v
```

`--output` 使用新目录或目录为空。综合运行约需一分钟，耗时取决于设备。运行先校验冻结组合，然后依次导出各实验族的检查点表格。

| 文件 | 职责 |
| --- | --- |
| `engine.py` | 计划队列、执行步进、收盘持仓、订单和成本。复用 5.1 的可用资金、整手与费用分配方法。 |
| `history.py` | 官方指数配对、共同交易日对照、滚动相对净值及六种入场。复用冻结分位和信号引擎。 |
| `stresses.py` | 固定分批、费用和订单对照，人工错误路径及分布。 |
| `run.py` | 数据入口、冻结账本校验、汇总、归因及实验清单。 |
| `report.py` | 中文报告和图表。 |
| `tests/` | 构造序列、账本复现、时间边界和既有成果保护。 |

[阶段入口与原始任务](../../../05-第五阶段/5.3-长周期与执行方式/README.md) · [报告及结果索引](../../results_stage5/execution/README.md)
