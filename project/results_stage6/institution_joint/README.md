# 6.3.7-C 合成验证复现

从 strategy 仓库根目录运行。联合验证本身使用 Python 3.12 标准库与仓库现有纯 Python 规则函数。第一个命令会为保留的 C2-01 预期不符返回 1，随后仍可运行单元测试和证据检查。输出只指向合成结果目录。

```powershell
python -X utf8 -m project.stage6.institution_joint.run --output project/results_stage6/institution_joint
python -X utf8 -m unittest -v project.stage6.institution_joint.test_joint
python -X utf8 -m project.stage6.institution_joint.verify_delivery
```

6.2回归在 `project/stage6/institution` 下运行 `python -X utf8 -m unittest -v test_funds`。6.3.6准入回归在 `project/stage6/admission_validation` 下运行 `python -X utf8 -m unittest -v test_admission`。D6-R1回归在 `project` 下运行 `python -X utf8 -m unittest -v stage6.portfolio_maintenance.d6r1.test_r1`。涉及旧对照的实际版本为 Python 3.12.0、NumPy 2.5.5、Pandas 3.1.2、SciPy 1.18.1。复跑用临时目标目录的SciPy版本，不修改项目依赖。

情景输入及预期 SHA-256 为 `e6886371afd5bc4f11431a0667d258072dd152b49449beb8957e059635978e7c`。两次结果 SHA-256 同为 `dbb49f0744009b2f43c0c09a3e16987bebc1202ddb01b8effb28f5f16d8f3e5e`。

[正式报告](../../../06-第六阶段/6.3.7-C/联合情景验证报告.md) · [代码及情景](../../stage6/institution_joint/) · [详细结果](scenario_results.csv) · [测试记录](test_results.txt) · [运行记录](run.log)
