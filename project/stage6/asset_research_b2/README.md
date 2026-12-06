# B2进行中代码

从仓库根目录依次运行：

```powershell
python project/stage6/asset_research_b2/recheck.py
python project/stage6/asset_research_b2/costs.py
python project/stage6/asset_research_b2/analysis.py
python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
```

代码只读历史输入，输出到 `project/results_stage6/asset_research_b2`。原始净值分红和下载哈希在raw，接口与公司行动尚需独立复核。分析文件是中间结果，不是完整研究交付。
