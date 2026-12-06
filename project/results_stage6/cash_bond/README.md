# 6.3.2-B1 数据与结果

- `raw/`：本次新增中债国债收益率曲线及006646 A类单位净值与抓取日志。公开数据下载时间、原始行数及接口在 `retrieval.json`；`manifest.json`包含实际分析输入SHA-256。
- `basic_statistics.csv`：3种债券工具的完整历史、2019及2022后共同区间指标；两权益仅作口径对照。
- `rolling_statistics.csv`：20/60/252有效报价日滚动收益与窗口内回撤分布。
- `fund_return_audit.csv`：006646现金分红再投资后年度收益与基金公司公告的差异。
- `market_regimes.csv`：固定环境条件的样本数与每日均值；高度重叠，仅描述。
- `correlations.csv`：同一有效报价日债券工具与两只权益ETF的Pearson和Spearman相关。
- `capital_feasibility.csv`：九个人工本金下，按2026-12-04收盘价及**人工**费率计算的单工具可行性；没有组合优化。
- `cash_tools.csv`、`bond_candidates.csv`、`product_constraints.csv`：产品定义、实际投资范围、费率、赎回限制、来源及查询日期。空白或“待核”不是零费用。
- `data_quality.csv`：可统计序列的日期、缺失、异常收益与分红检查。
- `test_results.txt`、`run.log`：真实执行记录。

第三方净值与官方分红和官方年度收益交叉核验通过，不代表逐日官方原始净值已全量取得。指标口径与限制见同阶段综合报告。所有文件仅供历史研究与工具调查。
