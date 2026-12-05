"""Chinese report and figures generated from the same statistical tables."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from stage4.charts import font

from .config import HORIZONS, METHODOLOGY, WINDOWS
from .valuation import INDUSTRY_2025, METHOD_2025, METHOD_2026, CSI_INDICATOR, LIXINGER


REPORT = "长期有效性与经济机制研究报告.md"
REFERENCE = "joint_strategy_2014"
NAMES = {"price": "价格", "total": "全收益", "c": "常数", "ct": "常数 + 趋势"}
SAMPLES = {"long_2010_joint": "2010起长史（含早期缺口）",
           "long_2010_joint_continuous_tail": "2010长史的连续尾段",
           "joint_post_publication": "发布后共同样本",
           "joint_strategy_2014": "2014起共同样本",
           "joint_etf_2019": "2019起ETF时期",
           "frozen_strategy_2014": "原冻结价格源2014起",
           "frozen_etf_2019": "原冻结价格源2019起"}


def percent(value):
    return f"{value:.2%}" if np.isfinite(value) else "—"


def decimal(value):
    return f"{value:.4f}" if np.isfinite(value) else "—"


def date(value):
    return pd.Timestamp(value).strftime("%Y-%m-%d") if pd.notna(value) else "—"


def draw(fig, folder, name):
    fig.savefig(folder / f"{name}.png", dpi=150, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def charts(output, panel, results):
    font()
    folder = output / "charts"
    folder.mkdir()
    colors = ["#246378", "#c56738", "#64568d"]
    fig, axes = plt.subplots(2, 1, figsize=(10.3, 6.4), sharex=True, layout="constrained")
    jointly = panel.dropna(subset=["log_ratio_price", "log_ratio_total"])
    x = (jointly[["log_ratio_price", "log_ratio_total"]] - jointly[
        ["log_ratio_price", "log_ratio_total"]].iloc[0])
    for c, idx, label in zip(colors, x, ("价格相对指数", "全收益相对指数")):
        axes[0].plot(x.index, np.exp(x[idx]), color=c, label=label, lw=1.4)
    axes[0].axvline(pd.Timestamp("2013-12-19"), color="gray", ls="--", lw=1, label="红利低波价格指数发布")
    axes[0].set_ylabel("相对表现（共同首日 = 1）")
    axes[0].legend(frameon=False, ncols=3)
    axes[1].plot(x.index, x.log_ratio_total - x.log_ratio_price, color=colors[2], lw=1.6)
    axes[1].set_ylabel("全收益减价格的相对对数增量")
    axes[1].axhline(0, color="gray", lw=.8)
    for ax in axes:
        ax.grid(alpha=.18)
    draw(fig, folder, "index_paths")

    rolling = results["rolling_statistics"].query("kind == 'price' and form == 'c'")
    fig, axes = plt.subplots(3, 1, figsize=(10.3, 8.4), sharex=True, layout="constrained")
    for color, width in zip(colors, WINDOWS):
        s = rolling[rolling.width.eq(width)]
        x_end = pd.to_datetime(s.end)
        for ax, column in zip(axes, ("ratio_mean", "phi", "beta")):
            ax.plot(x_end, s[column], color=color, lw=1.4, label=f"{width} 日")
    for ax, label in zip(axes, ("价格比值均值", "对数价格比 AR(1) φ", "对数点位回归 β")):
        ax.set_ylabel(label)
        ax.grid(alpha=.18)
    axes[1].axhline(1, color="gray", lw=.8)
    axes[0].legend(frameon=False, ncols=3)
    draw(fig, folder, "rolling_price")

    forward = results["forward_relative_returns"].query(
        "sample == 'episode_first_day' and definition != 'frozen_price_matched'")
    fig, axes = plt.subplots(1, 2, figsize=(10.7, 4.3), sharey=True, layout="constrained")
    for ax, side, label in zip(axes, ("growth", "dividend"), ("成长极端低位", "红利极端低位")):
        for color, (definition, piece) in zip(colors, forward[forward.direction.eq(side)].groupby("definition")):
            ax.plot(range(len(HORIZONS)), 100*piece.set_index("horizon").loc[list(HORIZONS), "median"],
                    marker="o", color=color, label="价格" if "price" in definition else "全收益")
        ax.axhline(0, color="gray", lw=.8)
        ax.set_xticks(range(len(HORIZONS)), HORIZONS)
        ax.set_xlabel("后续交易日")
        ax.set_title(label)
        ax.grid(alpha=.18)
    axes[0].set_ylabel("事件起点后相对收益中位数（%）")
    axes[0].legend(frameon=False)
    draw(fig, folder, "forward_episode_medians")

    target = results["stationarity_tests"].query("series == 'log_ratio' and test == 'ADF'")
    fig, ax = plt.subplots(figsize=(10.3, 4.8), layout="constrained")
    samples = target["sample"].drop_duplicates().tolist()
    for k, ((kind, form), piece) in enumerate(target.groupby(["index_kind", "form"])):
        places = [samples.index(s) + (k-1.5)*.14 for s in piece["sample"]]
        ax.scatter(places, piece.p_value, label=f"{NAMES[kind]} · {NAMES[form]}", s=29)
    ax.axhline(.05, color="#a44f43", ls="--", lw=1)
    ax.set_xticks(range(len(samples)), [SAMPLES[s] for s in samples], rotation=18, ha="right")
    ax.set_ylabel("ADF p 值")
    ax.legend(frameon=False, ncols=2)
    ax.grid(axis="y", alpha=.2)
    draw(fig, folder, "stationarity_comparison")


def report(output, coverage, results, events):
    s = results["stationarity_tests"]
    c = results["cointegration_tests"].query("method == 'engle_granger_mackinnon'")
    m = results["mean_reversion"]
    f = results["forward_relative_returns"]
    r = results["rolling_statistics"]
    z = results["structural_breaks"]
    e = results["index_return_decomposition"]
    nreject = int((f.p_holm < .05).sum())
    ninfer = int(f.p_raw.notna().sum())
    epi = events.direction.value_counts()
    section_data = []
    for row in coverage[coverage.series.isin(SAMPLES)].itertuples():
        label = SAMPLES[row.series]
        section_data.append(f"| {label} | {date(row.actual_start)} 至 {date(row.actual_end)} | {row.valid} | {row.missing} |")
    tab_data = "\n".join(section_data)
    table = []
    for (sample, kind, form), piece in s.query("series in ['ratio','log_ratio']").groupby(
            ["sample", "index_kind", "form"], sort=False):
        p = piece.set_index(["series","test"]).p_value
        table.append(f"| {SAMPLES[sample]} | {NAMES[kind]} | {NAMES[form]} | "
                     f"{decimal(p['ratio','ADF'])} / {decimal(p['ratio','KPSS'])} | "
                     f"{decimal(p['log_ratio','ADF'])} / {decimal(p['log_ratio','KPSS'])} |")
    tab_s = "\n".join(table)
    tab_c = "\n".join(
        f"| {NAMES[row.index_kind]} | {NAMES[row.form]} | "
        f"{'成长对红利' if row.direction == 'growth_on_dividend' else '红利对成长'} | "
        f"{decimal(row.alpha)} | {decimal(row.beta)} | {decimal(row.statistic)} | "
        f"{decimal(row.p_value)} | {'是' if row.eligible else '证据不足'} |"
        for row in c[c["sample"].eq(REFERENCE)].itertuples()
    )
    tab_m = "\n".join(
        f"| {NAMES[row.index_kind]} | {'原始比值' if row.series == 'ratio' else '对数比值'} | "
        f"{decimal(row.phi)} | {decimal(row.ci_low)} 至 {decimal(row.ci_high)} | "
        f"{decimal(row.lb_p20)} | {decimal(row.half_life)} |"
        for row in m.query("sample == @REFERENCE and series in ['ratio','log_ratio']").itertuples()
    )
    ftable = []
    for h in HORIZONS:
        row = dict(h=h)
        for side in ("growth", "dividend"):
            piece = f.query("sample == 'episode_first_day' and direction == @side and horizon == @h")
            pp = piece.set_index("definition")
            row[side] = " | ".join([
                percent(pp.loc["official_price_matched", "median"]),
                percent(pp.loc["official_total_matched", "median"]),
                str(int(pp.loc["official_total_matched", "independent_nonoverlap"])),
            ])
        ftable.append(f"| {h} | {row['growth']} | {row['dividend']} |")
    tab_f = "\n".join(ftable)
    base = e.loc[e["sample"].eq(REFERENCE)].iloc[0]
    focus_r = r.query("width == 1250 and form == 'c' and kind == 'price'")
    cir = r.drop_duplicates(["kind", "start", "end", "width"])
    r_est = int(cir.half_life_status.eq("estimated").sum())
    cusum = z[z.test.eq("cusum_ols_return_model")]
    base_s = s.query("sample == @REFERENCE and index_kind == 'price' and series == 'log_ratio'")
    a = base_s[base_s.test.eq("ADF")]
    k = base_s[base_s.test.eq("KPSS")]
    pair_n = int(c.eligible.sum())
    pair_reject = int((c.eligible & c.reject_05pct).sum())
    any_za = int(z.query("test == 'zivot_andrews'").reject_05pct.sum())
    total_za = int(z.test.eq("zivot_andrews").sum())
    station_sig = int((a.reject_05pct & ~k.set_index("form").reject_05pct.reindex(a.form).to_numpy()).sum())
    both_n = int((a.reject_05pct & k.set_index("form").reject_05pct.reindex(a.form).to_numpy()).sum())
    ratios = s[s.series.eq("log_ratio")].pivot(index=["sample", "index_kind", "form"], columns="test",
                                             values="reject_05pct")
    persistent = int((~ratios.ADF & ratios.KPSS).sum())
    eligible_res = m.query("sample == @REFERENCE and series == 'log_ratio' and index_kind == 'price'").iloc[0]
    logs = s[s.series.str.startswith("dlog_")]
    csi_n = int(results["valuation_coverage"].query("code == 'H30269' and metric == 'PE'").n_dates.iloc[0])
    report_text = f"""# 长期有效性与经济机制研究报告

冻结策略为 **rotation-75-stage3-frozen-v1**，行情截止 **2026-12-04**。本报告研究指数序列、历史极端状态和经济背景。所有结果只用于历史统计与模拟诊断。

## 主要结论

- **对数比值未获得平稳性支持。** 跨口径、样本和确定性项的 {len(ratios)} 组对数比值检验中，{persistent} 组在 5% 水平同时出现 ADF 未拒绝单位根、KPSS 拒绝其平稳原假设。2014 起官方价格对数比的两种设定中，{station_sig} 种支持平稳且 {both_n} 种两项都拒绝。水平点位和原始比值的部分规格出现两项都拒绝，不能据此断言精确的单位根模型。日对数收益的 ADF 拒绝单位根 {int((logs.test.eq('ADF') & logs.reject_05pct).sum())} 次。
- **自由系数协整缺乏稳定证据。** 常数和趋势、两种回归方向及各覆盖区间合计有 {pair_n}/{len(c)} 项达到本研究的 I(1) 前提判据。其中 {pair_reject} 项在名义 5% 水平拒绝无协整原假设。估计的 β 允许偏离 1，价格比的稳定性要用固定 β=1 的对数比结果判断。
- **均值回归半衰期未能可靠识别。** 2014 起价格对数比的 AR(1) 系数为 {decimal(eligible_res.phi)}，95% 区间上端为 {decimal(eligible_res.ci_high)}，且残差存在自相关。滚动窗口里的局部估计另列。
- **极端状态研究的有效事件有限。** 冻结阈值产生 {int(epi.get('growth',0))} 个连续成长区间与 {int(epi.get('dividend',0))} 个红利区间；两组都达不到 20 个非重叠事件的最低证据要求。{ninfer} 项达到 HAC 推断门槛，Holm 校正后有 {nreject} 项拒绝零均值。该门槛下无 p 值的行只给描述统计，空白不表示未拒绝。
- **可以量化价格与全收益的差异。** 2014 起同区间的成长相对红利累计变动，价格口径为 {percent(base.price_relative)}，全收益为 {percent(base.total_relative)}。估值和行业变化的历史定量解释仍缺数据。

## 数据范围与预处理

价格指数为 399006/H30269，全收益为 399606/H20269。2010-06-01 是创业板价格和全收益指数发布日，H30269 于 2013-12-19 发布。长序列在 2013-12-19 前的红利低波数据属于回溯计算，H20269 的独立发布日期仍待核实，以同族价格发布日期单独标注。2014 起原策略数据使用第四阶段冻结源，2019 起区间覆盖 ETF 共同历史期。本研究对 ETF 区间仍测指数，时点是共同观测交易日。 [深交所公告]({METHODOLOGY['growth_publication']}) · [中证指数资料]({METHODOLOGY['dividend']})

| 序列面板 | 实际区间 | 有效交易日 | 对日历缺少 |
| --- | --- | ---: | ---: |
{tab_data}

四个指数对照以共同观测日比较。早期缺口不插值，2010 起压缩观测的检验另列最后缺口后的连续尾段；滚动窗口和未来收益要求窗口内行情全部存在，涉及缺口或样本尾端者排除。官方国证存档最后交易日早于冻结源一天，所以配对实验可能提前一天结束。对数日收益为 Δlog(P)，简单相对收益为 exp(Δlog(G/D)) − 1。指数点位依赖基期规格，原始比值本身无固定经济标尺。

![价格和全收益相对路径](charts/index_paths.png)

## 平稳性与协整

ADF 的原假设是单位根。KPSS 的原假设是围绕常数或确定性趋势平稳。两者都拒绝时，趋势、结构变化、异方差或模型失配都可能影响读数；两者都未拒绝也保留不确定性。ADF 用 AIC 选滞后，KPSS 使用自动带宽，p 值超出表范围时保留边界提示。名义显著性判定按 1%、5%、10% 临界值。跨规格结果作为敏感性对照。

| 样本 | 口径 | 确定性项 | 原始比值 ADF / KPSS p | 对数比值 ADF / KPSS p |
| --- | --- | --- | ---: | ---: |
{tab_s}

![对数比值 ADF 对照](charts/stationarity_comparison.png)

I(1) 筛查要求 5% 下水平 ADF 未拒绝且 KPSS 拒绝，一阶差分 ADF 拒绝且 KPSS 未拒绝。自由 β 模型为 log(G) = α + β log(D) + ε，趋势规格增加归一化时间项 t/n。残差用 Engle–Granger 对应的 MacKinnon 临界值，原假设为无协整。未达到 I(1) 判据的自由 β 行仅保留为探索性结果；交换因变量可检验方向敏感性。固定 β=1 时，直接检验 log(G/D) 的单位根及平稳性，它与自由 β 残差的协整检验回答不同问题。

| 2014 起口径 | 确定性项 | 回归方向 | α | β | 协整统计量 | p | I(1) 前提 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
{tab_c}

## 均值回归与结构变化

AR(1) 为 xₜ = α + φxₜ₋₁ + εₜ。0 < φ < 1 时，点估计半衰期为 −ln(2)/ln(φ)，表示偏离模型均值的预期幅度减半需要多少期。只有 φ 与整段 HAC 置信区间均在 (0,1)、φ 距 1 至少 0.001、且 Ljung–Box 残差检查通过时才列出半衰期。区间是将 φ 的区间单调变换而得。自由 β 估计残差的 AR 区间只作描述，未计入两步估计误差。ACF 描述总的滞后相关，PACF 描述控制中间滞后后的相关。单位根或结构变化时二者主要供诊断。

| 2014 起口径 | 序列 | φ | 95% 区间 | Ljung–Box p(20) | 可报告半衰期（日） |
| --- | --- | ---: | --- | ---: | ---: |
{tab_m}

750、1250 和 1750 日窗口每 20 个交易日更新，另纳入最后一个可用窗口。1250 日价格对数比的 φ 历史估计范围为 {decimal(focus_r.phi.min())} 至 {decimal(focus_r.phi.max())}，同期两指数日收益相关范围为 {decimal(focus_r.return_correlation.min())} 至 {decimal(focus_r.return_correlation.max())}。每个口径与窗口只计一次，{len(cir)} 个滚动估计中有 {r_est} 个通过半衰期规则。滚动窗口大量重叠，不能当作独立重复证据。

Zivot–Andrews 检验允许一个内生断点，在常数、趋势、两者及三种端点修剪条件下共 {any_za}/{total_za} 项以名义 5% 拒绝单位根。收益回归的残差 CUSUM 有 {int(cusum.reject_05pct.sum())}/{len(cusum)} 项拒绝稳定性原假设，其近似 p 值可能受依赖性影响。另对相对收益均值用探索性的贪婪 BIC 搜索最多三个断点。滚动系数的变化与正式检验提供的证据强度不同。所有断点都是事后定位。

![不同窗口的滚动估计](charts/rolling_price.png)

## 极端状态后的相对收益

极端状态完全复用冻结价格源、排除当天基准样本的扩张分位数和 1,250 日分位数，以及原有阈值。使用所有候选日、每段连续候选状态的第一日、以及保持未来窗口不重叠的第一日子集。事件文件另列达到连续 5 日确认的时间，本实验以状态起点为研究锚点。下表统一为**成长相对红利**的收益，负值表示红利相对强。

| 后续交易日 | 成长极端后价格中位数 | 全收益中位数 | 非重叠事件 | 红利极端后价格中位数 | 全收益中位数 | 非重叠事件 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
{tab_f}

可用非重叠事件和日历容量均至少为 20 时，才在全候选日与合并事件样本上使用交易日 Bartlett HAC，带宽 max(20, 2h)，并在所有可计算的方向、期限、口径与样本上统一做 Holm 校正。非重叠样本补报循环区块 Bootstrap 区间。重叠少不保证事件独立，事件个数较少时仍可能受到单一市场阶段主导。样本尾端未达到期限的事件不计算后续收益。

![极端状态后的相对收益](charts/forward_episode_medians.png)

## 估值、股息再投资与指数结构

国证历史报价可得，但该接口的字段没有 PE、PB 或股息率。中证 H30269 估值表在截止日内仅有 {csi_n} 个日期，包含总股本和计算用股本两种 PE 与股息率口径。历史配对数据、相同估值定义和历史发布时点仍缺，配对样本有效数量为零。候选变量为相同口径下的 log(PE_G/PE_D)、log(PB_G/PB_D) 和股息率差；非正 PE/PB 在对数比口径下剔除，零股息在已验证时保留，以百分点统一单位。公开的其他历史供应商接口需认证。本次未回填。 [国证指数详情]({METHODOLOGY['cni_valuation']}) · [中证原始估值表]({CSI_INDICATOR}) · [历史接口说明]({LIXINGER})

相对再投资增量定义为 Δlog(TR_G/TR_D) − Δlog(P_G/P_D)。2014 起共同样本为 {decimal(base.relative_reinvestment_log_wedge)} 对数点，创业板和红利低波自身为 {decimal(base.growth_reinvestment_log)} 与 {decimal(base.dividend_reinvestment_log)}。这个差值来自公开指数价格与全收益的共同样本，反映再投资口径影响相对表现，无法单独解释具体日期的估值或行业贡献。

创业板选取 100 只样本，红利低波以高股息低波动筛选 50 只并按股息率加权，长期暴露随选样、权重和行业构成变化。国证公告可核实 2025-06-16 引入 ESG 负面剔除和定期调整时 20% 个股权重上限，当次披露部分行业结构。2026-12-14 起逐步向 15% 上限迁移，生效日晚于冻结日。缺少两指数连续历史成分与一致行业权重，尚未验证行业变化与统计断点的关系。 [创业板编制方案]({METHODOLOGY['growth']}) · [红利低波资料]({METHODOLOGY['dividend']}) · [2025 修订]({METHOD_2025}) · [历史行业披露]({INDUSTRY_2025}) · [2026 修订]({METHOD_2026})

## 证据分级与 5.3 衔接

| 类别 | 结论 |
| --- | --- |
| 有直接统计或账面证据 | 日收益单位根检验与相对再投资差异可按固定样本重算。 |
| 样本内现象 | 历史极端区间的相对收益和滚动系数有波动。期限越长，可用非重叠事件越少。 |
| 相互冲突或不稳定 | ADF 与 KPSS、价格与全收益、不同确定性项以及自由 β 的方向结果分别保留。 |
| 尚无法验证的机制 | 相对估值对比值及未来相对收益的解释、行业配置与断点的关系。 |
| 数据问题 | 早期日历缺口、发布前追溯段、全收益独立发布日期及估值历史覆盖。 |
| 5.3 可复核事项 | 扩充可靠的历史口径，冻结新的观察规则并留存按时间可追溯的诊断，复核制度变化前后以及更长区间的稳定性。 |

诊断变量分为数据质量、统计证据不足、统计关系变化、经济解释变化。样本内没有证据给出 3–5 年的固定策略有效期。

## 结果索引

- [数据覆盖](data_coverage.csv) · [指数序列](index_series.csv) · [实验参数、依赖和哈希](experiment_manifest.json)
- [平稳性](stationarity_tests.csv) · [协整](cointegration_tests.csv) · [协整残差（压缩 CSV）](cointegration_residuals.csv.gz)
- [AR(1) 与半衰期](mean_reversion.csv) · [ACF/PACF](acf_pacf.csv) · [滚动结果](rolling_statistics.csv) · [结构变化](structural_breaks.csv)
- [未来相对收益](forward_relative_returns.csv) · [事件样本](independent_events.csv) · [连续事件区间](event_intervals.csv)
- [估值覆盖](valuation_coverage.csv) · [经济机制分析](valuation_analysis.csv) · [价格与全收益分解](index_return_decomposition.csv)
- [诊断变量](diagnostic_candidates.csv) · [运行日志](run.log) · [测试结果](test_results.txt)
"""
    (output / REPORT).write_text(report_text, "utf-8")
