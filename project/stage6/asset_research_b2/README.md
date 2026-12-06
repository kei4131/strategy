# B2进行中代码

从仓库根目录依次运行：

```powershell
python project/stage6/asset_research_b2/recheck.py
python project/stage6/asset_research_b2/costs.py
python project/stage6/asset_research_b2/analysis.py
python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
```

代码只读历史输入，输出到 `project/results_stage6/asset_research_b2`。原始净值分红和下载哈希在raw，接口与公司行动尚需独立复核。分析文件是中间结果，不是完整研究交付。

## B2-1 数据质量复现

```powershell
python project/stage6/asset_research_b2/fetch_b21.py --out project/results_stage6/asset_research_b2/raw
python project/stage6/asset_research_b2/quality_b21.py
python project/stage6/asset_research_b2/inventory_b21.py
python project/stage6/asset_research_b2/prepare_fx_b21.py
python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
```

`fetch_b21.py`已存在的输入直接作为缓存，缺失文件才下载；遇限流即停止。公司行动、累计净值与年度核验详情见结果目录的 `b2_1_*.csv`。QDII不同市场收盘及FRED中午汇率不同时，禁止视为同步成交。原有 `fetch.py` 不能替代公司行动独立核验。

## B2-2 收尾复现

```powershell
python project/stage6/asset_research_b2/research_b22.py
python project/stage6/asset_research_b2/environments_b22.py
python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
```

统计表含数据等级、区间和右截尾；环境输出为描述结果；先前结果以`pre_final_b2_2_`保留。

## B2-3复现

运行 `python project/stage6/asset_research_b2/catalogue_b23.py`、`python project/stage6/asset_research_b2/costs_b23.py` 和 `python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v`。情景表采用gzip压缩；持续费用代理仅为假设，联接基金费用豁免与实际渠道费用须复核。
