# 5.4.2 基础回测复现

在仓库的 `project` 目录运行，使用仓库的冻结结果与现有 Python 依赖。本次用 Python 3.12。数据无需联网。程序要求空结果目录。图表命令只使用已导出的数表。

```powershell
python -m pip install -r requirements.txt
$target = "$env:TEMP/strategy-5.4.2-replay"
python -B -m stage5.portfolio_base.run --preregistration d5471e00fabd68e20c3e1e70f06113afbcb28387 --out $target
python -B -m stage5.portfolio_base.charts $target
$env:PYTHONPATH = "$PWD/stage5"
python -B -m unittest discover -s stage5/portfolio_base/tests -v
```

`inputs.py` 读取经过冻结校验的行情、权益拆分及债券公告，区分研究层和日期。`engine.py` 复用冻结轮动与 B 会计接口，适配权利快照、现金应收及三模块穿透。`metrics.py` 跟踪净值、回撤、相对路径、滚动窗口及贡献。`audit.py` 独立计算份额和收益。`run.py` 汇总预登记情景。`charts.py` 以已经导出的数表重建全部图。清单记录下载和实验输入的哈希，版本以本次交付的日期和前置提交为准。

图表中的 ETF 调整价、份额账本和理论指数边界见报告。旧 A 和 B 以及冻结模块只读。历史全部回归测试按日志列出的 11 个套件分别运行，其中两套旧测试还可使用一并提交的输入样例。无券商和真实账户连接。

[研究成果及参数](../../results_stage5/portfolio_base/README.md)
