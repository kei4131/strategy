# 6.4.3–6.4.4 联合验证证据

| 制品 | 含义 |
| --- | --- |
| [preregistered_cases.json](preregistered_cases.json) | 锁定输入、独立推导、期待字段，43例。 |
| [actual_results.json](actual_results.json) | 最终合成输出，含已确认回报、待对账、审计及历史截面。 |
| [legacy_results.json](legacy_results.json) | 实现前执行的6例旧入口对照，含真实异常。 |
| [initial_mismatch.json](initial_mismatch.json) | 首次新实现的失配行与原实际输出哈希。 |
| [run_log.txt](run_log.txt) | Python执行、12项新测试、11项旧测试、原28项重放及新证据复算。 |
| [参考源码](../../stage6/ledger_supervision/) | 监督、独立审计、净值和核验器。 |

在仓库 project 目录运行：

    python -m stage6.ledger_supervision.run --output joint.local.json
    python -m stage6.ledger_supervision.verify results_stage6/ledger_supervision/preregistered_cases.json joint.local.json --legacy results_stage6/ledger_supervision/legacy_results.json
    python -m stage6.ledger_supervision.legacy_probe results_stage6/ledger_supervision/preregistered_cases.json legacy.local.json
    python -m unittest stage6.ledger_supervision.test_reference stage6.ledger_foundation.test_reference -v

输出中的分数字符串为精确值，null表示不可判定或不适用。合成结果不代表生产软件结项或启用资格。 [阶段交付](../../../06-第六阶段/6.4.4/README.md)
