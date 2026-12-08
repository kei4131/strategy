# 6.4.1–6.4.2 合成核算验证

| 制品 | 用途 |
| --- | --- |
| [预登记情景](preregistered_cases.json) | 合成输入、手工独立推导、锁定输出及制度／候选标记。 |
| [实际输出](actual_results.json) | 28 个情景的完整输出，候选单列，含各时点投资指标。 |
| [运行和测试日志](run_log.txt) | 实际运行环境、命令、独立校验、测试与重跑输出哈希。 |
| [参考代码及独立核验器](../../stage6/ledger_foundation/) | Python 3.12.0 标准库，单币种、精确有理数、合成事件按序重放。 |
| [审查入口](../../../06-第六阶段/6.4.2/README.md) | 合同、边界、规划与正式核验。 |

在策略仓库的 project 目录运行下列命令。把实际输出写到独立路径可核同一预登记的重放一致性。

    python -m stage6.ledger_foundation.run --output results_stage6/ledger_foundation/replay.local.json
    python -m stage6.ledger_foundation.verify results_stage6/ledger_foundation/preregistered_cases.json results_stage6/ledger_foundation/replay.local.json
    python -m unittest stage6.ledger_foundation.test_reference -v

小数与分数字符串表达精确研究量，null 表示不可定或不适用。这里的会话及账本证据均为合成，复跑不访问账户、私人账本或行情渠道。
