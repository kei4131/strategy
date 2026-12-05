# 第五阶段 5.2 · 长期有效性与经济机制

本模块读取第四阶段冻结快照和发布机构的长周期行情。它按事先固定的统计规则输出历史诊断。涉及策略的部分复用原冻结双窗口阈值。冻结行情截止 2026-12-04。

在仓库的 project 目录、已按第三阶段配置 Python 环境后运行。

```powershell
.\.venv\Scripts\python.exe -m pip install -r stage5/mechanism/requirements.txt
.\.venv\Scripts\python.exe -m stage5.mechanism --output results_stage5/mechanism_recheck
.\.venv\Scripts\python.exe -m unittest discover -s stage5/mechanism/tests -v
```

重跑输出目录需为空。默认使用随模块保存的中证估值摘录，可用 `--valuation-snapshot` 显式指定同结构的数据文件。估值输入即使缺失也会生成覆盖和无法检验的记录。依赖版本、随机种子、样本参数和输入 SHA-256 随运行保存。

- `data.py` 对齐发布机构长历史、冻结策略数据和交易日历。
- `econometrics.py` 执行单位根、协整、AR(1)、滚动及结构变化检验。
- `forward.py` 合并连续极端状态、对齐未来窗口并处理依赖性。
- `valuation.py` 记录历史估值覆盖、指数编制来源和候选诊断变量。
- `report.py` 与 `run.py` 负责中文报告、图表和运行输出。

[实验结果](../../results_stage5/mechanism/README.md)
