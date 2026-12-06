# 6.3.2-B1 研究代码

本目录独立于第五阶段冻结策略与组合账本。`fetch_public.py`下载中国债券信息网国债收益率曲线和006646第三方单位净值；`run.py`读取这些新增文件及既有已审计ETF收益，计算描述性指标；`catalogue.py`生成查询日的法规/产品文件摘要；`test_run.py`验证分红、费用、边界与无未来数据。

在仓库根目录、已安装 `akshare pandas numpy` 的Python环境，首次研究使用下列命令。若要复跑，请把 `project/results_stage6/cash_bond` 换成新的空目录，并在其 `raw/` 放入相同输入快照；下载新数据也必须使用新的空目录。

```powershell
python project/stage6/cash_bond/fetch_public.py --out project/results_stage6/cash_bond/raw
python project/stage6/cash_bond/run.py --repo . --external project/results_stage6/cash_bond/raw --out project/results_stage6/cash_bond
python project/stage6/cash_bond/catalogue.py --out project/results_stage6/cash_bond
python -m unittest discover -s project/stage6/cash_bond -p test_run.py -v
python -m unittest discover -s project/stage6/institution -p test_funds.py -v
```

已有结果目录不会被覆盖。下载脚本仅用于刷新公开数据，本次实际研究仍固定截至2026-12-04，不能将未来日期直接混入。下载失败不影响既有原始文件。场内交易费率是标注的人工示例，不是实际券商报价。
