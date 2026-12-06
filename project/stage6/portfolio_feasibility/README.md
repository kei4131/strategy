# 6.3.3-B 算法、运行和字段

在仓库根运行，Python 3.12，依赖版本见结果的 manifest。本次使用 SciPy 1.18.1 的 MILP（HiGHS），另需 NumPy、pandas、Matplotlib。使用仓库已有环境或安装缺失依赖到本地 Python 环境。

```powershell
python -B project/stage6/portfolio_feasibility/run_b.py --out local-b-results
python -B -m unittest discover -s project/stage6/portfolio_feasibility -p "test_*.py" -v
python -B -m unittest discover -s project/stage6/capital_feasibility -p "test_*.py" -v
python -B -m unittest discover -s project/stage6/asset_research_b2 -p "test_*.py" -v
python -B project/stage6/portfolio_feasibility/audit_b.py local-b-results
```

输出目录须为空。本次不联网运行实验，新增点价来源保存在 inputs.py 和 tool_evidence.csv。先验数据和独立验证的数表另见[结果目录](../../results_stage6/portfolio_feasibility/README.md)。

- inputs.py 登记权重、报价、费率和证据等级。allocation.py 管理独立预算、局部严格下降、约束优化。metrics.py 生成两个权重口径及集中度。maintenance.py 只在已存在持仓和现金上增加新现金。historical_risk.py 仅消费 5.4.3 共同严格日收益。
- 组合方法 min_error 最小化按 P 分母的 L1，min_fee 和 min_cash 分别在 L1 ≤ 0.05 下优化买入费和剩余现金。用互斥整数变量在最低佣金和比例佣金之间分段。金额约束按 P 缩放，使用 double。每次求解时限 5 秒，目标相对 gap 0。复核解的资金和约束容差为 max(1e-7 元，P×1e-9)，比例容差 1e-9。浮点容差内的负零余额记录为零。返回 Solve error 时原问题关闭 presolve 再求一次并记录前后状态。
- portfolios.csv.gz 的核心组 case=core；system 区分四种工具体系。mapping_complete、required_tools_missing 记录工具覆盖，unfilled_assets 记录有工具但未形成持仓。整手、费用、误差目标及现金不足均可能造成未成交，可查目标预算、参考价、最优解与单工具证据。状态 infeasible 的优化情景没有相应配置明细。solver_note 保留重试或无解说明。
- holdings.csv.gz 由 scenario_id 关联，按资产 ID 唯一。ETF 单位为百份一手，场外仅保留 net_value_cny 金额单位。gross 和 net 权重分母分别是 P 和 P−买入费。overshoot_value 是超过初始目标金额部分。现金消费为已付费用与未投入余额的分列。
- maintenance.csv 的 before_l1 以新增资金已到账但未购买为比较起点。after_l1 固定使用整条情景开始持仓价值、旧现金及全部新增资金之和作分母。maintenance_steps.csv.gz 的每步权重按该步费前分母，步骤、scenario_id、asset 为唯一键。原持仓数量不进入可用现金。
- 待选工具层的费用来源和数据等级由 tool_evidence.csv 提供，E3 的最低申购、份额精度及个人渠道资格仍未知。未做实际订单，工具研究状态保持条件性。有些渠道、费用条件无法量化，结果保留证据边界。
