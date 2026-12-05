"""Result-bound report and visuals."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from stage4.charts import font
from .events import HORIZONS


def fmt(value):
    return f"{value:.2%}" if np.isfinite(value) else "—"


def render(output, f, signal):
    font()
    folder = output/"charts"
    folder.mkdir()
    b1 = f["conditional_return_comparison"]
    pairs = f["anchor_paired_differences"]
    joint,models = f["percentile_joint_statistics"],f["predictive_model_results"]
    pred = models[models["sample"].eq("expanding")]
    unit = f["unit_root_robustness"]
    hist = f["diagnostic_history"]

    def save(fig,name):
        fig.savefig(folder/f"{name}.png",dpi=145,bbox_inches="tight")
        plt.close(fig)

    fig,axes = plt.subplots(1,2,figsize=(10,3.9),sharey=True,layout="constrained")
    for ax,(kind,sub) in zip(axes,b1.groupby("kind")):
        for direction,label in (("growth","成长极端"),("dividend","红利极端")):
            x = sub[sub.state.eq(direction)].set_index("horizon").loc[list(HORIZONS)]
            ax.plot(range(6),100*x.same_year_minus_normal,marker="o",label=label)
        ax.set_xticks(range(6),HORIZONS)
        ax.set_title("价格指数" if kind=="price" else "全收益指数")
        ax.axhline(0,color="gray",lw=.8); ax.set_xlabel("期限（交易日）")
    axes[0].set_ylabel("与同年普通状态的均值差（百分点）")
    axes[0].legend(frameon=False)
    save(fig,"conditional_comparison")

    fig,axes = plt.subplots(1,2,figsize=(10,4.3),layout="constrained")
    grids = [joint.query("kind == @kind and horizon == 60").pivot(index="full_bin",columns="recent_bin",values="mean")
             for kind in ("price","total")]
    counts = [joint.query("kind == @kind and horizon == 60").pivot(index="full_bin",columns="recent_bin",values="n")
              for kind in ("price","total")]
    limit = max(np.nanmax(np.abs(grid.where(n.ge(20)))) for grid,n in zip(grids,counts))
    for ax,grid,n,title in zip(axes,grids,counts,("价格指数","全收益指数")):
        heat = ax.imshow(grid.where(n.ge(20)),cmap="RdBu_r",vmin=-limit,vmax=limit,origin="lower")
        ax.set(xlabel="近期分位组",ylabel="全历史分位组",title=title+" · 60 日")
        for i in range(7):
            for j in range(7):
                ax.text(j,i,str(n.iloc[i,j]),ha="center",va="center",fontsize=7)
    fig.colorbar(heat,ax=axes,label="相对对数收益均值")
    save(fig,"joint_percentile")

    fig,axes = plt.subplots(1,2,figsize=(10,3.8),sharey=True,layout="constrained")
    for ax,(kind,sub) in zip(axes,pred.groupby("kind")):
        for name,rows in sub.groupby("model"):
            ax.plot(range(6),rows.set_index("horizon").loc[list(HORIZONS),"r2"],marker="o",label=name)
        ax.set_xticks(range(6),HORIZONS)
        ax.set_title("价格指数" if kind=="price" else "全收益指数")
        ax.axhline(0,color="gray",lw=.8); ax.set_xlabel("期限（交易日）")
    axes[0].set_ylabel("扩张预测 R²（相对 M0）")
    axes[0].legend(frameon=False,ncols=2)
    save(fig,"forecast_r2")

    fig,axes = plt.subplots(2,1,figsize=(10,5.4),sharex=True,layout="constrained")
    for kind,sub in hist.query("width == 1250").groupby("kind"):
        label = "价格指数" if kind=="price" else "全收益指数"
        axes[0].plot(sub.date,sub.phi,label=label)
        axes[1].plot(sub.date,sub.trailing_cusum_stat)
    axes[0].axhline(1,color="gray",lw=.8)
    axes[0].set_ylabel("滚动 AR(1) 系数")
    axes[0].legend(frameon=False)
    axes[1].set_ylabel("滚动收益 CUSUM 统计量")
    save(fig,"trailing_diagnostics")

    rows = []
    for h in HORIZONS:
        s = b1.query("kind == 'price' and horizon == @h").set_index("state")
        rows.append(f"| {h} | {fmt(s.loc['growth','same_year_minus_normal'])} | "
                    f"{fmt(s.loc['dividend','same_year_minus_normal'])} | "
                    f"{s.loc['growth','nonoverlap_episodes']} / {s.loc['dividend','nonoverlap_episodes']} |")
    b1table = "\n".join(rows)
    r2 = pred.pivot(index=["kind","horizon"],columns="model",values="r2")
    counts_p = (r2[["M1","M2","M3"]]>0).sum()
    both_better = ((r2.M3>r2.M1)&(r2.M3>r2.M2)).sum()
    examples = "\n".join(
        f"| {kind} | {h} | {fmt(v.M1)} | {fmt(v.M2)} | {fmt(v.M3)} |" for (kind,h),v in r2.iterrows()
    )
    stable_m3 = int(pred.query("model == 'M3'").r2_ci_low.gt(0).sum())
    f500 = pred.query("horizon == 500 and model == 'M3'").iloc[0]
    unit_global = unit[unit["sample"].ne("original_local_half_life")]
    local = unit[unit["sample"].eq("original_local_half_life")].drop_duplicates(["kind","width","start","end"])
    n_unit = int(unit_global.reject_05.sum())
    s = signal.candidate
    event_count = s[s.ne(s.shift())].value_counts()
    confirmed = pairs.query("horizon == 5 and kind == 'price' and event_type == 'episode'")
    confirmed_n = int(confirmed.paired_anchors.sum())
    n_actual = f["event_anchor_cases"].query("kind == 'price' and horizon == 5 and anchor == 'fill'").shape[0]
    anchor_60 = pairs.query("horizon == 60 and kind == 'price' and event_type == 'episode'").set_index("direction")
    slopes = f["nonlinear_state_analysis"].query("kind == 'price' and horizon == 1 and type == 'interaction_ols'").set_index("term").coefficient
    ct = f["valuation_source_attempts"]
    audit = f["original_mechanism_recheck"]
    b7 = f["diagnostic_associations"]
    ranges = hist.query("kind == 'price' and width == 1250")
    report = f"""# 5.2 补充研究报告（5.2-B）

冻结版本 **rotation-75-stage3-frozen-v1**，行情截至 **2026-12-04**。原 5.2 与既有结果完整保留。本报告是 Codex 研究交付，等待 GPT 综合正式审查。

## 1. 极端状态相对普通状态（B1）

先等冻结分位数有效。普通状态指两种冻结候选条件都未满足，无条件样本使用所有同时有信号状态与有效未来行情的日期。价格和全收益标签取相同交易日及完整区间，无插值。相对简单收益为指数比值的增长率，正值表示创业板相对红利低波走强。

同历史期对照在**相同起始日历年**先分别求均值，再按极端组在各年占比加权。字段同时记录可匹配年份与有效日期。这样控制了年度构成，仍可能有年内风格及位置差异。无条件包含极端日，因此相对无条件差和极端对普通差回答不同问题。

| h | 成长极端减同年普通（价格） | 红利极端减同年普通（价格） | 非重叠起点（成长／红利） |
| ---: | ---: | ---: | ---: |
{b1table}

冻结状态为成长 {int(event_count.get('growth',0))} 段、红利 {int(event_count.get('dividend',0))} 段。任何极端期限均未达到原 5.2 的 20 个非重叠事件门槛，因此对照只报告描述结果。某些期限有较大均值差，但独立证据仍不足。

![同年条件对照](charts/conditional_comparison.png)

## 2. 四类时间锚点（B2）

首次候选按区间起点，首次确认按连续第 5 日。短区间不会进入确认样本。历史冻结信号表按成交月和信号月限制生成目标，并和冻结成交文件逐行核对日期及方向。配对表显示 {confirmed_n} 个区间可比较候选和首次确认，理论相隔 4 个交易日。冻结开盘成交共 {n_actual} 次，其中一次初始建仓、三次后续切换。目标与成交的指数对照从各自**收盘**开始，排除成交日前的收益及成交当日开盘至收盘的变化。

模拟成交的 ETF 口径另列两只标的各自收益及相对收益，从经公司行动调整的**成交开盘**到第 h 个后续交易日收盘，包含开盘后的当日变化；成交前隔夜收益不进入。ETF 口径未计策略费用与实际组合净值。窗口缺失与右截尾单列，锚点可用数及非重叠数随期限变化，全部只做描述。按同事件配对，60 日价格口径「确认锚点减候选锚点」的平均差为成长组 {fmt(anchor_60.loc['growth','mean'])}、红利组 {fmt(anchor_60.loc['dividend','mean'])}。另保存「成交减目标」的同事件收益差，避免把短区间淘汰误当锚点收益效应。

## 3–4. 动态分位数及双窗口增量（B3）

固定分组边界 0/10/20/40/60/80/90/100%，左闭右开且最后一组包含 100%。联合表完整列出 49 格；不足 20 日的格标记稀疏，图表不填补。Pearson 与 Spearman 使用重叠标签，区间按长度 max(20, 2h) 成块联合重采样，至少有 10 个整块容量时报告点态区间。不采用随机打乱或 IID 显著性检验。均值指标以未来相对对数收益为目标，公式为 log[R(t+h)/R(t)]。

M0 为扩张均值，M1 为全历史分位数，M2 为近期分位数，M3 联合。初始至少 500 个已完整观测标签，每 20 个交易日重估。训练标签终点严格早于本轮验证首日，验证期间保持系数固定。各模型用相同可评估日期。报告 RMSE、MAE、方向命中和相对 M0 的样本外 R²。该验证是按历史时间回放，真正前瞻结果仍缺。

| 口径 | h | M1 R² | M2 R² | M3 R² |
| --- | ---: | ---: | ---: | ---: |
{examples}

12 个口径×期限组合中，M1/M2/M3 的正 R² 分别为 {int(counts_p.M1)}/{int(counts_p.M2)}/{int(counts_p.M3)}；M3 有 {int(both_better)} 个组合点估计超过两种单窗口。M3 有 {stable_m3} 个点态区间下界大于零。500 日有效预测起点只有 {int(f500.n)} 天，小于一个预测窗口长度。该期限的正 R² 缺少可用区块区间。损失差用同日配对移动区块区间，比较未控制跨规格的家族错误率。整体缺乏稳定样本外预测能力及联合窗口增量的证据。

![联合分位格与样本数](charts/joint_percentile.png)

![扩张窗口样本外 R²](charts/forecast_r2.png)

## 5. 局部与非线性（B4）

对完整标签估计普通状态的截距和距过去均值的斜率，以及两种极端的截距与斜率增量。过去均值用滞后 1 日期、窗口 1,250 日且至少 750 个观测；状态边界沿用冻结值。价格口径下一日斜率点估计为普通 {slopes.distance:.4f}、成长 {slopes.distance+slopes.growth_x:.4f}、红利 {slopes.distance+slopes.dividend_x:.4f}。事件数量限制适当的状态交互推断，表中只给条件描述与拟合系数。未做阈值单位根检验。局部反转、状态关联、全局平稳和严格非线性均值回归是不同命题。

## 6. 近单位根与协整（B5）

DF-GLS 使用固定滞后 0/5/10/20；Phillips–Perron tau 使用带宽 5/10/20/40，均报告常数与趋势，单位根为原假设，采用相应检验临界值。全样本口径共 {len(unit_global)} 行，名义 5% 拒绝 {n_unit} 行；全局敏感性包括长历史连续尾段、官方共同区间、原冻结区间。不同规格共享行情，拒绝计数是规格敏感性。复跑原 5.2 仍为 24 组对数比值 ADF 未拒绝且 KPSS 拒绝平稳，以及 26 个进入 I(1) 门槛的协整规格均未拒绝无协整。

对原先标注可估的 {len(local)} 个去重滚动窗口，补做上述检验和残差 Ljung–Box / ARCH-LM。只有全部单位根规格拒绝且三项残差检查不拒绝才标记通过保守预检，共 {int(local.local_preliminary_assumptions_pass.eq(True).sum())} 个通过。预检也不能单独证明区间平稳。未用 IID bootstrap 复算高持久性价格水平；全样本半衰期仍无法可靠识别。

## 7. 历史估值和行业（B6）

登记 {len(ct)} 项公开来源或访问条件。国证报价接口有长期行情但无所需估值字段。国证历史样本入口和中证成分权重均只返回一个可用日期。中证估值 20 日，PE/股息率有两套股本口径，无 PB；其他公开页面有访问限制或指标对象不匹配。理杏仁历史接口需认证，未获取订阅数据。没有可靠的同口径长期配对样本。

可用方案是取得两侧有原始历史发布时点、PE 盈利期间与股本口径、PB 定义、股息率统计期间和行业分类版本的成套资料。负 PE 留存原值与缺失原因，做对数 PE 比时剔除非正值，可靠的股息率零值可保留。按真实发布时间配对并保存历次编制修订。不能从当前成分倒推历史估值。

## 8. 长期诊断历史（B7）

输出每 20 日的尾随 ADF、KPSS、β、φ、价格与全收益差、极端持续期、已成熟的同期极端条件收益和收益回归 CUSUM。尾随 1250 日价格 φ 范围 {ranges.phi.min():.4f}–{ranges.phi.max():.4f}，表中另列 750 和 1750 日。相对后续收益的探索性 Spearman 共 {len(b7)} 个规格，每行记录非重叠数量，不做显著性宣称。过往事件的 60 日收益仅在已到期后进入历史均值，完整样本定位的断点不进入滚动诊断。已知行情按各交易日进行回放；源档历史修订的时间戳无法完整追溯。

![尾随诊断](charts/trailing_diagnostics.png)

## 9. 证据缺口、复跑与执行差异

无法从现有数据可靠推断极端状态的独立事件效应、全局或局部稳定均衡及半衰期、长期估值与行业因果解释，也无法代替未来未知市场上的前瞻验证。5.2-B 不调整冻结信号和交易方式。B1/B2/B4/B7 的关系按相应样本限制作为描述，B3 区间受持久性、有效块数、历史复用和多规格比较限制。

原 5.2 在独立输出目录完整复跑。复核表有 {len(audit)} 项，包括九张原表对账与单独重算的 OLS φ、I(1) 门槛、事件合并与非重叠计数及收益分解。数值容差为绝对 1e-10、相对 1e-9。这是 Codex 复核，正式 GPT 审查仍待开展。

[结果文件索引](README.md) · [参数与输入哈希](experiment_manifest.json) · [测试](test_results.txt) · [运行日志](run.log)
"""
    (output/"5.2补充研究报告.md").write_text(report,"utf-8")
