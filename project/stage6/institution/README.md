# 6.2.7 人工情景模块

使用 Python 3.12 标准库，从仓库 project 目录运行。6.3.2-A 审查修正后，`distribution` 新增 `planned_spending` 预算参数：先基本生活、必要储备、已计划非必要消费，最后投资候选。消费预算并非第四个资金池；确认后若入账须归属生活池并单独保留预算标签。

```powershell
python -B stage6/institution/run.py --out "$env:TEMP/strategy-institution-replay"
```

输出目录必须为空。审查修正版运行10项构造测试和16类人工情景，其中原14类保留编号，情景7输入及预期已修正，新增15、16检验储备缺口先于计划消费。审查前原结果保留在 `results_stage6/institution/`，修正后结果位于 `results_stage6/institution_review/`。CSV金额为分。无网络、真实账本或交易账户依赖。`funds.py`只验证给定可用现金的归属、缺口建议和已确认事实入账，授权、资产买卖和实际资金可用需未来单独设计。

制度与调查见[第六阶段](../../../06-第六阶段/README.md)，修正结果见[新情景数表](../../results_stage6/institution_review/scenarios.csv)，原始结果见[审查前情景数表](../../results_stage6/institution/scenarios.csv)。
