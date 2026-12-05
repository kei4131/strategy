# 5.3-B 执行可行性补充研究

以冻结行情、5.1 的合法股数分配以及 5.3 的目标迁移与账本为基础。在仓库 `project/` 目录执行，依赖版本见[实验清单](../../results_stage5/execution_supplement/experiment_manifest.json)。

```powershell
python -B -m stage5.execution_supplement --output ./results_stage5/execution-supplement-rerun
python -B -m unittest discover -s stage5/execution_supplement/tests -v
```

输出使用新目录。主命令先独立复跑 5.3，再运行六组补充实验。也可用 `--original-recheck` 指向一次现有的独立 5.3 复跑输出。主程序生成入场 CSV，公仓成果用 gzip 压缩该原始大表。

| 模块 | 职责 |
| --- | --- |
| `ledger.py` | 原始股数、现金与复利，复用 5.1 分配器，扩展迁移现金目标。 |
| `entries.py` | 原月度起点、六种入场、同档目标及收敛统计。 |
| `execution.py` | 分批、单事件延迟、克隆状态后相对路径。 |
| `audit.py` | 独立输出复跑核对、冻结净值和隔夜／日内归因。 |
| `report.py` | 中文报告与研究图表。 |
| `tests/` | 可成交时序、现金计息、整数股数、构造冲突、原成果保护。 |

[预登记与初审档案](../../../05-第五阶段/5.3-长周期与执行方式/README.md) · [5.3-B 结果索引](../../results_stage5/execution_supplement/README.md)
