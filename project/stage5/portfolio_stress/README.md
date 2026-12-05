# 5.4.5 压力研究复现

从仓库的 `project` 目录运行。冻结快照与 5.4.2–5.4.4 已提交文件为只读输入。新输出目录须为空。命令先执行新增断言、现实验收及原 190 项回归，再计算历史事件和运行已批准分支。历史回归额外需要 SciPy、Statsmodels 和 Arch。

```powershell
python -m pip install -r requirements.txt scipy statsmodels arch
$target = "$env:TEMP/strategy-5.4.5-replay"
python -B -m stage5.portfolio_stress.run --preregistration 3ae89ef6b04e0f9e1e6a0773dd116ff634b2a81e --out $target
python -B -m stage5.portfolio_stress.charts $target
```

- `history.py` 用资产收益生成事后历史观察，再关联原账本和分时归因。相对路径使用同层 A。
- `synthetic.py` 构造固定份额的 G/V、资产路径配对和零收益控制。
- `realistic.py` 复用 5.4.4 原始份额容器、整数规划、费用和成交入账。S4 适配器只处理已授权的外层时钟、锁定和有限故障。
- `test_stress.py` 是本阶段新增构造检验，旧会计与回归验证由入口顺序运行。
- `run.py` 输出清单、测试、运行日志及数表，`charts.py` 只读结果。

[结果索引](../../results_stage5/portfolio_stress/README.md)
