# C-R1 合成验证复现

在仓库根执行下列命令。历史回归按C原说明在各用例目录运行指定入口。实际环境为Python 3.12.0，历史回归使用NumPy 2.5.5、Pandas 3.1.2和临时目标目录中的SciPy 1.18.1。不会读取真实账户或行情。

```powershell
python -X utf8 -m project.stage6.institution_joint_r1.baseline --output project/results_stage6/institution_joint_r1/baseline_before.json
python -X utf8 -m project.stage6.institution_joint_r1.run --output project/results_stage6/institution_joint_r1 --matrix "06-第六阶段/6.3.7-C-R1/修正前后对照与制度追溯.csv"
python -X utf8 -m unittest -v project.stage6.institution_joint_r1.test_r1
python -X utf8 -m project.stage6.institution_joint_r1.verify_delivery
```

[旧入口反例实际输出](baseline_before.json) · [修正结果](outcomes_after.json) · [运行日志](run.log) · [测试日志](test_results.txt) · [原C复现规范](../institution_joint/README.md)
