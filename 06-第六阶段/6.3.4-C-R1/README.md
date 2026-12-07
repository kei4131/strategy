# 6.3.4-C-R1 八阶段资产配置深化

**6.3.4-C-R1具体配置主线候选已交付，等待GPT独立审查及用户最终配置路线选择。** D 及后续阶段未启动。

- [八阶段配置选择报告](八阶段配置选择报告.md)包含两条完整候选路线、可选分支总览、逐阶段配置能力及两张图。
- [配置成长技术报告](6.3.4-C-R1具体资产配置成长主线报告.md)说明计算边界、前序证据、待决事项及 D 的核验清单。
- [64 组可行性及分资产数表](八阶段本金可行性数表.md) · [分支库](可选配置分支.md) · [科技树与 N01–N10 映射](科技树编号与能力映射.md)。
- [C 正式审查与用户决定](../6.3.4-C/正式审查与C-R1决策.md) · [原始任务](../历史档案/6.3.4-C-R1原始任务.md) · [验收记录](验收与复现记录.md) · [测试日志](test_results.txt)。

## 复算

在本目录使用 Python 3.12、Matplotlib 3.11 或可兼容的版本。需要 Windows 微软雅黑或通过 `--font` 指定可显示中文的字体文件。输入依赖前序证据 CSV 和冻结清单。本轮只读取已有点价与费率，未运行历史回测。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$replay = Join-Path ([IO.Path]::GetTempPath()) 'cr1-allocation-replay'
python check_feasibility.py --output $replay
python -m unittest -v test_feasibility.py
```
