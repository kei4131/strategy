# 5.4.4 外部再平衡与现实交易约束数表

统一顺序为冻结确认后的内部轮动优先、外部调拨随后。理论可成交时钟是共同观察收盘，ETF 是共同真实开盘。金额为元，比例为小数。案例以 `case_id` 连接，账本和成交表的连接列名为 `case`。

| 数据 | 文件 |
| --- | --- |
| 完整理想、整数、现金替代和资金流网格 | [案例与绩效](cases.csv) · [关键阶段超额与权益卖出](phase_rebalance.csv) |
| 追加资金对照 | [有无资金流](funding_vs_control.csv) · [月首缺口修复](funding_repair.csv.gz) |
| 风险与基准 | [实际风险贡献](risk_contribution.csv) · [120/252 会话滚动风险](risk_rolling.csv.gz) · [原 R0 复现](approved_r0_reproduction.csv) |
| 执行与会计 | [模拟成交](trades.csv.gz) · [指令、目标和未达成状态](targets.csv.gz) · [调拨、公司行动与现金](cash_entries.csv.gz) · [一手门槛](bond_one_lot.csv) |
| 逐日账本 | [代表场景可读例](daily_examples.csv.gz)。全量逐日账本的文件名为案例表列 `bucket` 加 `.npz`，可按案例名解码。 |
| 验证和归档 | [三类独立复算](independent_replays.csv) · [实验清单与哈希](manifest.json) · [历史保护](protected_files.json) · [日志](run.log) · [测试](test_results.txt) · [发布文件哈希](release_manifest.json) |

`targets` 同时保存收盘确认、尚未执行（含截止末日）、执行日和未成交目标。`trigger_equity` 与 `pre_equity` 分别为确认时的权益模块权重和实际执行前权重。`post_equity_assets` 是成交后实际权益证券权重。各腿 `goal_*` 与 `actual_shares_*` 的差值为未满足持仓目标。低于交易单位、预算不足及最低佣金造成的选择差异各自有计数。单位净值仅按投资盈亏变化，新增资金用当刻单位净值发行新单位。

`trades` 内的 `quantity` 是模块账本份额，理想动态为调整价格经济份额。`market_quantity_raw` 用同刻确有的原始价格折算理论市场净量；现实层当日成交份额已经是原始整数份额。净额化对照的 `matched` 与 `market_gross` 区分配对金额与市场成交额。各腿买卖记录及 `cash_entries` 里的调拨不会重复增加底层资产。

[净值与回撤](charts/01_nav_drawdowns.png) · [权益资金与证券](charts/02_exposure_control.png) · [实际风险归因](charts/03_realized_risk.png) · [本金与可实现性](charts/04_capital_and_feasibility.png) · [本金与费用](charts/05_capital_and_fees.png) · [债券门槛与闲置现金](charts/06_bond_threshold_and_cash.png) · [追加资金对照](charts/07_funding_effects.png)

[报告](../../../05-第五阶段/5.4-整体资产组合/5.4.4/5.4.4外部再平衡与现实交易约束研究报告.md) · [复现与 NPZ 导出](../../stage5/portfolio_rebalancing/README.md)
