# 6.2.7 人工情景模块

使用 Python 3.12 标准库，从仓库 project 目录运行。

```powershell
python -B stage6/institution/run.py --out "$env:TEMP/strategy-institution-replay"
```

输出目录必须为空。先运行8项构造测试，再执行14类人工情景，生成CSV、测试记录和运行记录。CSV金额为分。无网络、真实账本或交易账户依赖。funds.py只验证给定可用现金的归属、缺口建议和已确认事实入账，授权、资产买卖和实际资金可用需未来单独设计。

制度与调查见[第六阶段](../../../06-第六阶段/README.md)，结果见[情景数表](../../results_stage6/institution/scenarios.csv)。
