# 6.3.5-A 研究产物与复现

| 资料 | 路径 |
| --- | --- |
| 场景选择与精确输入 | [矩阵](scenario_matrix.csv) · [方法共用输入](scenario_inputs.json) |
| 数值与资产明细 | [综合比较](method_comparison.csv) · [逐资产与现金维度](asset_allocations.csv) |
| 守恒和失败 | [无预算与失败](failed_and_held.csv) · [旧函数最小复现](legacy_failure.json) |
| 独立核验 | [HiGHS/SLSQP](independent_optimization.csv) · [固定种子性质检查](synthetic_properties.csv) |
| 运行与冻结 | [运行日志](run.log) · [测试日志](test_results.txt) · [输入输出清单](manifest.json) · [冻结指纹](frozen_hashes.csv) |

CSV 中文以 UTF-8 BOM 保存。金额通常以整数或精确分数字符串表示，误差统计为 0–1 权重单位，平方误差为平方单位。空列表示该值未获认可或无定义，读者不得填零当作实际。M4_L2 是平方和，M4_Linf 为最大绝对误差。旧现金和新增现金优先归因只影响归属列，已锁定和应收不重复出现在战略现金或可用现金中。证券计划未执行。L1 包含非目标现金一维。

从仓库 `project/` 运行。主算法为 Python 有理数。独立程序使用 SciPy 1.18.1、NumPy 2.5.5、Python 3.12.0。若已安装同版本，无需额外搜索路径；此次复用本地研究依赖目录，未更新其他研究环境。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$folder=Join-Path ([IO.Path]::GetTempPath()) 'stage635a-replay'
python -m stage6.portfolio_maintenance.run_a --output $folder
python -m unittest -v stage6.portfolio_maintenance.test_maintenance
```

旧路径复现以子进程只读导入 6.3.3-B 的代码并注入指定求解状态，既有文件与输出保持原位置。计算只读取冻结清单做 SHA-256 核验，不读取行情来拟合参数。 [研究入口](../../../../06-第六阶段/6.3.5-A/README.md)
