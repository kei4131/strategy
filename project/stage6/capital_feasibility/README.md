# 6.3.3-A 复现与字段

只读引用第五阶段冻结行情与6.3.2-B2-3费用函数，不连接账户。Python依赖pandas、numpy，版本及输入哈希见结果`manifest.json`。在仓库根目录运行：

```powershell
python project/stage6/capital_feasibility/run.py --out <一个空目录>
python -m unittest discover -s project/stage6/capital_feasibility -p "test_*.py" -v
python -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
python project/stage6/capital_feasibility/audit.py
```

审计脚本读取仓库内本次结果；自定义输出先比对再使用。输出必须为空目录，避免覆盖旧成果。`etf_feasibility.csv.gz`是三只ETF的预算情景；`threshold_sensitivity.csv`是独立价格与费率下的首手、预算比例及人工经济性观察；`fund_feasibility.csv.gz`为八份基金费用假设，实际状态因最低额与渠道未知而保留unknown。`tool_rules_and_sources.csv`从B2-3候选库复制并补充官方概要及历史来源；费用和可用性不可按未知项赋零。

资金利用率按名义成交额/预算，费用、剩余现金分别列示；成本比率分别以实际成交额、预算、总投资资金为分母，无成交时成交额分母为空。场外`conditional_*`表示纯算术，不代表产品和渠道可用。
