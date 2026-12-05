# 第五阶段 5.1 本金与执行约束研究

在原项目根目录运行，使用项目中已有的 Python 环境。

```powershell
.\.venv\Scripts\python.exe -m stage5.capital --output .\results_stage5\capital_recheck
.\.venv\Scripts\python.exe -m unittest discover -s stage5/capital/tests -v
```

若省略输出参数则写入 `results_stage5/capital`。为保留历史结果，运行器要求输出目录是新目录或空目录。运行期间仅使用第四阶段冻结输入。依赖 NumPy、Pandas、Matplotlib 及用于逐日账本的 PyArrow，现有 Streamlit 环境已包含 PyArrow。

| 文件 | 职责 |
| --- | --- |
| `config.py` | 本金、费用、交易单位和数据位置 |
| `market.py` | 冻结哈希、未复权价格与公司行动，复用原有信号与排程 |
| `allocation.py` | 合法份额和逐笔费用，向下取整及最小偏差整数求解 |
| `ledger.py` | 逐日现金、份额、权益与交易核对 |
| `experiments.py` | 主实验、压力情景、冻结验证和结果表 |
| `plots.py`、`report.py` | 可视化及中文报告 |
| `__main__.py` | 命令入口及运行日志 |
| `tests/` | 原冻结结果、当日约束和资金账本的回归测试 |

报告包含统一案例编号及 Parquet 查询示例。所有结果仅为历史模拟。
