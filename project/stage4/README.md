# 第四阶段可靠性验证

冻结行情截至 2026-12-04。主版本为 75/25，100% 为对照。第四阶段模块写入独立的结果目录。

在原项目根目录运行以下命令。输出目录需要是新目录。

    .\.venv\Scripts\python.exe -m stage4 --source-dir results_stage4/source_data --output-dir results_stage4_recheck
    .\.venv\Scripts\python.exe -m unittest discover -s stage4/tests -v

如需联网重新下载行情，可以向新目录运行以下命令。报告使用归档的固定源快照。

    .\.venv\Scripts\python.exe -m stage4.collect --output-dir stage4_source_retry

- collect.py 获取独立发布源和长历史，归档错误与哈希。
- sources.py 核对报价、公司行动、分位数和净值，运行长周期实验。
- simulation.py、experiments.py 负责向量化账本、参数网格与随机对照。
- stress.py 使用历史重放、人工冲击及隔离的数据更新演练。
- statistics.py、charts.py、report.py 生成统计、图表和报告。
