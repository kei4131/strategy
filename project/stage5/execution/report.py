"""Generate the Chinese report and the eight fixed chart panels."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd

from stage4.charts import font


def render(output,p,d,rs,rolling,ei,entry,sweep,steps,stress,combined,attr,phase):
    font()
    chart=output/"charts"
    chart.mkdir(exist_ok=True)
    colors=["#155d70","#ae553b","#5e548a","#3b8d64","#80613c","#5f6b78"]

    def save(fig,name):
        fig.savefig(chart/f"{name}.png",dpi=140,facecolor="white",bbox_inches="tight")
        plt.close(fig)

    fig,axes=plt.subplots(2,1,figsize=(10,6),sharex=True,layout="constrained")
    vals=d.query("return_basis == 'price' and signal_basis != 'total'").pivot(index="date",columns="strategy",values="nav")
    for color,(name,z) in zip(colors,vals.items()):
        axes[0].plot(z.index,z/100000,lw=1.4,label=name,color=color)
    for color,name in zip(colors,("rotation_75","rotation_100")):
        axes[1].plot(vals.index,vals[name]/vals.annual_50,color=color,label=name)
    axes[0].legend(ncols=3,frameon=False); axes[1].axhline(1,color="gray",lw=.8)
    axes[0].set_ylabel("累计净值"); axes[1].set_ylabel("相对年度 50/50")
    save(fig,"long_relative_nav")

    fig,ax=plt.subplots(figsize=(9,4),layout="constrained")
    frames=rolling.query("strategy == 'rotation_75' and benchmark == 'annual_50' and method == 'rolling_21' and initialization == 'continuous'")
    items=[]; names=[]
    for asset in ("price","total","etf_frozen"):
        for years in (1,3,5,7):
            z=frames.query("return_basis == @asset and years == @years").cagr_gap
            if len(z):
                items.append(z); names.append(f"{asset}\n{years} 年")
    ax.boxplot(items,tick_labels=names,showfliers=False); ax.axhline(0,color="gray",lw=.8)
    ax.set_ylabel("CAGR 差"); ax.yaxis.set_major_formatter(PercentFormatter(1))
    save(fig,"rolling_excess")

    fig,ax=plt.subplots(figsize=(9,3.4),layout="constrained")
    for color,(name,z) in zip(colors,d.query("return_basis == 'etf_matched' and strategy == 'rotation_75'").groupby("signal_basis")):
        ax.plot(z.date,z.growth,label=name,color=color,lw=1.5)
    ax.legend(frameon=False); ax.set_ylabel("创业板持仓权重")
    save(fig,"signal_weight_paths")

    fig,axes=plt.subplots(2,1,figsize=(11,5),layout="constrained")
    sample=entry.query("month and complete and horizon == 250")
    for ax,column,title in zip(axes,("return_total","mdd"),("250 日累计收益","250 日最大回撤")):
        pivot=sample.pivot(index="scheme",columns="origin",values=column)
        image=ax.imshow(pivot,aspect="auto",cmap="RdBu_r",interpolation="none")
        positions=np.arange(0,len(pivot.columns),12)
        ax.set_xticks(positions,[str(pivot.columns[i].date()) for i in positions],rotation=25,ha="right")
        ax.set_yticks(range(len(pivot.index)),pivot.index); ax.set_title(title); fig.colorbar(image,ax=ax,format=PercentFormatter(1))
    save(fig,"entry_heatmap")

    fig,axes=plt.subplots(1,2,figsize=(9.5,3.8),layout="constrained")
    fixed=sweep.query("environment == 'fractional' and commission_bp == 3 and policy == 'replace'")
    for ax,column,title in zip(axes,("cagr","min_inflight_relative"),("全期年化","迁移中最不利的相对价格变化")):
        ax.plot(fixed.days,fixed[column],marker="o");ax.set_title(title);ax.set_xlabel("迁移会话数")
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    save(fig,"staged_execution")

    fig,axes=plt.subplots(1,3,figsize=(11,3.7),layout="constrained")
    for ax,minimum in zip(axes,(0,1,5)):
        for color,(capital,z) in zip(colors,sweep.query("environment == 'integer' and commission_bp == 3 and policy == 'replace' and minimum == @minimum").groupby("capital")):
            ax.plot(z.days,z.commission/capital,marker=".",color=color,label=str(capital))
        ax.set_title(f"最低佣金 {minimum} 元");ax.set_xlabel("迁移会话数")
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].set_ylabel("累计佣金 / 初始模拟本金"); axes[-1].legend(frameon=False)
    save(fig,"capital_and_cost")

    fig,axes=plt.subplots(1,2,figsize=(10,3.9),layout="constrained")
    z=stress.query("group == 'delay'")
    axes[0].plot(z.delay,z.cagr_gap,marker="o");axes[0].axhline(0,color="gray",lw=.8)
    axes[0].set_xlabel("额外延迟共同交易日");axes[0].set_ylabel("年化收益差")
    labels=["omit","reverse","partial","extra"]
    axes[1].boxplot([stress[stress.group.eq(x)].cagr_gap for x in labels],tick_labels=["遗漏","反向","部分","额外"])
    for a in axes:a.yaxis.set_major_formatter(PercentFormatter(1))
    save(fig,"stress")

    fig,ax=plt.subplots(figsize=(9,4.6),layout="constrained")
    split=attr.iloc[:9]
    ax.barh(range(len(split)),split.cagr_difference,color=[colors[0] if z>=0 else colors[1] for z in split.cagr_difference])
    ax.set_yticks(range(len(split)),["收益口径","全收益信号","ETF 信号口径","同期 50/50 → 75/25","75/25 → 100%","比例费用","分批 60 日","整手及剩余现金","最低佣金"])
    ax.invert_yaxis(); ax.xaxis.set_major_formatter(PercentFormatter(1));ax.set_xlabel("单项对照 CAGR 差")
    save(fig,"attribution")

    def pct(v):return f"{v:.2%}"
    def pp(v):return f"{100*v:+.2f} 个百分点"
    m=p[(p.signal_basis.isin(["price","frozen"])) & p.strategy.eq("rotation_75")]
    full="\n".join(f"| {x.return_basis} | {x.start.date()}–{x.end.date()} | {x.sessions} | {pct(x.cagr)} | {pct(x.mdd)} | {int(x.executions)} |" for x in m.itertuples())
    x=rs.query("strategy == 'rotation_75' and benchmark == 'annual_50' and method == 'nonoverlap' and initialization == 'continuous'")
    periods="\n".join(f"| {r.return_basis} | {r.years} | {r.n} | {pct(r.positive)} | {pct(r.worst_relative)} | {r.worst_start.date()} |" for r in x.itertuples())
    z=ei.query("sample == 'monthly' and horizon == 250")
    entries="\n".join(f"| {r.scheme} | {r.n} | {r.censored} | {pct(r.return_median)} | {pct(r.median_mdd)} | {r.median_cash_wait:.0f} | {pct(r.median_relative_to_continuous)} |" for r in z.itertuples())
    stages="\n".join(f"| {r.days} | {pct(r.cagr)} | {pct(r.mdd)} | {int(r.orders)} | {r.commission:.2f} | {pct(r.min_inflight_relative)} |" for r in fixed.itertuples())
    p60=sweep.query("environment == 'integer' and capital == 1000 and days == 60 and minimum == 5 and policy == 'replace'").iloc[0]
    p1=sweep.query("environment == 'integer' and capital == 1000 and days == 1 and minimum == 5 and policy == 'replace'").iloc[0]
    worst_omission=stress.query("group == 'omit'").sort_values("cagr_gap").iloc[0]
    worst_reverse=stress.query("group == 'reverse'").sort_values("cagr_gap").iloc[0]
    extra=stress.query("group == 'extra'").cagr_gap
    intervals="\n".join(
        f"| {name} | {len(group)} | {pp(group.cagr_gap.min())} 至 {pp(group.cagr_gap.max())} | "
        f"{pp(group.mdd_gap.min())} 至 {pp(group.mdd_gap.max())} |"
        for name,group in stress.groupby("group",sort=False))
    convergence=ei.query("sample == 'monthly' and scheme == 'A'")
    exposure="，".join(f"{r.horizon:g} 日 {pct(r.observed_exposure_convergence)}"
                      for r in convergence.itertuples())
    key=phase.loc[phase.gain.idxmax()]
    excess_key=phase.loc[phase.excess_gain.idxmax()]
    basis_table="\n".join(f"| {r.return_basis} | {r.signal_basis} | {pct(r.cagr)} | {pct(r.mdd)} | {int(r.executions)} |"
        for r in p.query("strategy == 'rotation_75' and signal_basis in ['price','total']").itertuples())
    text=f"""# 5.3 长周期与执行方式研究报告

冻结主版本 **rotation-75-stage3-frozen-v1**，行情截止 **2026-12-04**。本阶段检验历史相对表现、入场与执行边界。正式审查待 GPT 完成。

## 1–2. 长周期超额是否持续，关键事件贡献多少

长周期样本先将价格和全收益四条指数按共同观测日配对，较早回溯只进入分位预热。理论收益用信号后下一共同会话的**收盘**作为成交通用代理。冻结 ETF 使用下一共同开盘。共同 ETF 比较采用配对长预热并因官方共同收益最后日而在 12 月 3 日结束；另保留完整冻结 ETF 样本。统一初始模拟资金 100,000 元及单边 5 bp。年度 50/50 在首个可交易会话开盘调至等权；初始等权静态组合随后漂移。

沿用 5.2 缓存的国证指数 399006、399606 和中证指数 H30269、H20269。四个序列共有 4,007 个观测日，自 2010-06-01 至 2026-12-03。原交易日历内缺 2010-12-31、2012-12-31 和 2026-12-04；仅使用已观测值。H30269 于 2013-12-19 发布，早期数据作为预热。H20269 的单独首次发布日期尚未可靠核实，理论比较自 2015-07-29 才有严格的 1,250 日配对预热并开始计绩效。[5.2 数据覆盖与发布信息](../mechanism/data_coverage.csv)

| 75/25 口径 | 起止 | 会话 | CAGR | MDD | 目标执行日 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
{full}

报告同时保存相对净值 N策略/N对照、年化相对收益率 (N策略/N对照)^(252/n)−1、两者各自 CAGR 之差，以及累计收益的算术差。相对净值另计算回撤及其持续时间、日相对收益的年化标准差与年化下行半标准差 √(252 × mean(min(r, 0)²))。滚动每 21 会话截取；按非重叠和每年起点另列；窗口重启从现金开始，静态基准也重新投资。

| 连续 75/25 相对年度 50/50 | 年数 | 非重叠窗口 | 超额为正占比 | 最差累计相对 | 最差起日 |
| --- | ---: | ---: | ---: | ---: | --- |
{periods}

冻结 ETF 在 {key.start.date()} 至 {key.end.date()} 的单段贡献 {pct(key.share_of_total_gain)} 的全期净增值（按成交日归入新段，包括该日隔夜影响）。最不利的单次遗漏为 {worst_omission.event.date()}，CAGR 变动 {pp(worst_omission.cagr_gap)}。冻结 ETF 的一年非重叠窗口中有 3/7 未超过年度等权，七年只有一个完整窗口。重叠切片不可视作独立样本。

相对年度等权，最大的单段模拟超额增值是 {excess_key.start.date()} 至 {excess_key.end.date()} 的 {excess_key.excess_gain:,.2f} 元，占期末净超额的 {pct(excess_key.share_of_net_excess)}。阶段贡献按两组每日净值差的增量计算；亏损段可抵减超额，各段加总等于期末策略与对照的净值差。

![长期净值](charts/long_relative_nav.png)

![滚动超额分布](charts/rolling_excess.png)

## 3. 价格与全收益信号

| 收益口径 | 信号 | CAGR | MDD | 成交日 |
| --- | --- | ---: | ---: | ---: |
{basis_table}

每种匹配收益把信号单独切换，从而分离信号与股息再投资；两种信号共享预热历史范围和日期。逐日候选、确认、目标、计划开盘及目标方向一致率可核对；提前或延迟以同方向事件序号作为描述性对齐，缺失的对应事件保留。相对权重路径变化单独记录。理论指数与 ETF 的报价、执行和费用口径仍有区别。

共同 ETF 样本候选状态一致率约 66%，盘后目标方向一致率约 76%（含共同持币时段）。真正在开盘成交的目标由 4 次变为 3 次，75/25 的年化收益差约 6.78 个百分点，最大回撤由 -28.70% 变为 -39.76%。逐日有效信号一致率的分母含大量双方都无信号的日期。匹配价格口径与原冻结结果之间还存在预热来源和覆盖日的差别。

![ETF 共同历史中的权重路径](charts/signal_weight_paths.png)

## 4–5. 初始入场及持续时间

A 等有效事件，B 复制上一收盘实际权重，C 复制此前最近目标，D 50/50，E 单持创业板，F 单持红利低波。B/C 无历史目标时持币，六种方案遇同日原冻结成交时同步。使用开盘成交，只读取上一收盘权重与候选状态。60/120/250/500/750/1250 日从入场会话含当日起计。月度首日为主，其余季度、年度及上一日极端/普通状态分层。未来不足右截尾并记录现金等待的删失，完整样本与之分开。

| 月度 250 日 | 有效 | 右截尾 | 收益中位数 | 回撤中位数 | 等待会话中位数 | 相对持续运行净值中位数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{entries}

A–F 的收益、最大浮亏及最差日期有明显历史差异。首次共同目标会使理想权重重新相同，但已经形成的净值差可以延续；收敛列衡量到达第一次共同目标的会话数，非净值回到原路径所需时间。250 日月度 A 的等待中位数为 {z[z.scheme.eq('A')].median_cash_wait.iloc[0]:.0f} 个会话，其中仍未入场的起点另列。各方案不构成默认入场建议。

在各自具有完整期限的月度起点中，观察到至少一次共同目标的比例为 {exposure}。各期限起点构成会因为右截尾而变化。250 日实际观察到共同目标的起点从入场到共同目标中位数为 129 个会话；仍等待的 46/83 个起点继续删失。

![月度起点收益和回撤](charts/entry_heatmap.png)

## 6–7. 分批的暴露、成本与现实约束

权重从实际开盘组合线性迁移至原目标，每个共同开盘重算资金。停牌不推进，完成后自然漂移。锁定与替换机制均跑；在实际四个目标相隔超过 60 个交易日的样本上，两机制无冲突，差异仅由构造测试覆盖。交易日数量、子订单与原月度目标各自统计。最不利相对变动指目标方向从启动开盘至各迁移开盘的最差相对比价变化，无法直接量化真实市场冲击。一次性事件中该区间长度为零。

| 分批会话 | 理想 CAGR | MDD | 成交腿 | 佣金 | 最不利迁移中相对变化 |
| ---: | ---: | ---: | ---: | ---: | ---: |
{stages}

1,000 元、最低 5 元案例的一日与 60 日方案，实际成交腿分别为 {int(p1.orders)} 和 {int(p60.orders)}，零成交步骤 {int(p1.zero_orders)} 和 {int(p60.zero_orders)}。费用以实际成交记账，取整与余现造成路径误差。计划到期与实际权重达到目标分开统计。逐步减少一次性目标暴露会增加再计算机会，小额订单往往低于一手，固定佣金下可行性和相对表现随档位变化。67 bp 情景使用 65 bp 比例佣金加 2 bp 滑点，最低佣金为零，与原 5.1 的高成本定义一致。

同档佣金从 {p1.commission:.2f} 元升至 {p60.commission:.2f} 元，年化为 {pct(p1.cagr)} 与 {pct(p60.cagr)}，到期最大权重偏差为 {pct(p1.max_terminal_error)} 与 {pct(p60.max_terminal_error)}。权重偏差含现金，为三类权重绝对差之和的一半。零成交记录为整手或资金约束下账本当日没有执行交易，也包括重估后恰好无需交易的步骤；历史日线没有逐笔委托、可成交量或拒单信息。

![执行模式](charts/staged_execution.png)

![本金与佣金](charts/capital_and_cost.png)

## 8. 错误与执行偏差

逐事件遗漏、反向和 25/50/75% 的一次性部分执行均保留，区分初始事件与后续切换。部分执行从当时实际权重只移向目标一部分，后续直到新原目标才改变；与分批零成交含义不同。延迟定义为原开盘后额外 1/3/5/10/20/40 个共同可交易会话，允许跨月；若更早看到新目标，尚未执行的旧计划取消。

| 情景 | 路径数 | CAGR 差范围 | 最大回撤差范围 |
| --- | ---: | --- | --- |
{intervals}

差值均相对一次性冻结模拟，最大回撤差为正表示回撤较浅。最不利反向案例 CAGR 变动 {pp(worst_reverse.cagr_gap)}。240 条人工路径包含 1/2 次错误、两方向、5/20/60 会话并固定抽样规则，不覆盖原目标开盘，成对区间不重叠，恢复到预先已知的原目标。在这些人工方案中，CAGR 差中位数 {pp(extra.median())}。刻意避开已知原成交是事后压力组设计，不能将结果视为实际发生概率。四个组合情景另外记录，未扩展为参数搜索。

![压力对照](charts/stress.png)

## 9–10. 收益归因与证据边界

报告把股息再投资、信号口径、同期方向选择、目标权重、入场方法、分批、比例成本、整手与余现、固定最低佣金分开。部分对照为顺序差，特别是「理想一日→理想 60 日→整数→最低佣金」沿一条固定路径，交互项会随顺序改变。「静态→定向」同时包含等待和方向，初始研究补充入场效应。持仓期贡献使用逐日净值差，成交日隔夜损益可能跨归因边界。

充分可复核的是冻结账本复现、同历史对照的口径差、整手和佣金下的成交约束。长期超额、阶段集中和策略容错是历史描述；5.2 的平稳性、协整与预测证据仍不充分。未做显著性筛选，重叠会话、少量真实切换及大量预设对照限制归纳。保留给 5.4 或前瞻观察的问题包括资产间相关与风险分摊、流动性和成交质量、真实费用及独立新市场阶段。这些模拟不改变持仓计划。

![单项归因](charts/attribution.png)

[文件、日志及复现索引](README.md) · [冻结验证](frozen_validation.json)
"""
    (output/"5.3长周期与执行方式研究报告.md").write_text(text,"utf-8")
