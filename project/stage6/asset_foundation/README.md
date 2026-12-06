# 6.3.2-A 有限量化调查

输入为仓库已有冻结快照及5.4.3计算的日经济收益，不联网、不改原始行情、不重新运行历史策略。需要Python 3.12、pandas 3.1.2、NumPy 2.5.5（实际记录版本见结果清单）。

从 `project` 的上级仓库根目录运行：

```powershell
python -B project/stage6/asset_foundation/run.py --out "$env:TEMP/strategy-asset-foundation"
python -B -m unittest discover -s project/stage6/asset_foundation -p test_run.py -v
```

输出目录须为空。`data_inventory.csv`列文件自身覆盖，`basic_metrics.csv`以`carry`口径描述同区间实际ETF经济收益并包含停牌陈旧估值及复牌一次结转；`same_period_correlations.csv`以`strict`口径剔除陈旧零收益和跨期桥接；`one_lot_examples.csv`是2026-12-04快照与人工费用假设；`input_manifest.json`记录每份输入哈希。缺失日不插值。详情见[研究报告](../../../06-第六阶段/6.3.2-A/6.3.2-A候选资产与投资工具基础研究.md)。
