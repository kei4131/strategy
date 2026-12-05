"""Render the public 5.3-B research note and fixed comparison figures."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
from matplotlib.ticker import PercentFormatter
import numpy as np

from stage4.charts import font


def pct(x):
    return f"{x:.2%}"


def pp(x):
    return f"{100*x:+.2f}"


def render(out,entry,convergence,cash,cash_full,rounding,risk,pairs,trace,paths,delay,night,audit,frozen):
    font()
    charts=out/"charts"
    charts.mkdir(exist_ok=True)
    colors=["#145a70","#b45235","#5d4f91","#26755d"]

    def save(fig,name):
        fig.savefig(charts/f"{name}.png",dpi=140,facecolor="white",bbox_inches="tight")
        plt.close(fig)

    monthly=entry.query("cohort == 'month' and horizon == 250 and method == 'down' and minimum == 5")
    realistic = monthly.pivot(index="capital",columns="scheme",values="median_return_minus_wait")
    fig,ax=plt.subplots(figsize=(8,4.2),layout="constrained")
    values=realistic.to_numpy()
    vmax=max(.01,abs(values).max())
    image=ax.imshow(values,aspect="auto",cmap="RdBu_r",norm=TwoSlopeNorm(vmin=-vmax,vcenter=0,vmax=vmax))
    for i,j in np.ndindex(values.shape):
        ax.text(j,i,f"{values[i,j]:.1%}",ha="center",va="center",fontsize=8,
                color="white" if abs(values[i,j])/vmax>.57 else "#172235")
    ax.set_xticks(range(6),list(realistic.columns)); ax.set_yticks(range(len(realistic)),realistic.index)
    ax.set_ylabel("模拟本金／元"); ax.set_title("250 日入场收益差中位数 · 对照同档等待 A · 最低佣金 5 元")
    fig.colorbar(image,ax=ax,format=PercentFormatter(1))
    save(fig,"entry_by_capital")

    fig,axes=plt.subplots(1,2,figsize=(10,4),layout="constrained")
    group=entry.query("cohort == 'month' and scheme == 'A' and capital == 1000 and minimum == 5 and method == 'down'")
    axes[0].plot(group.horizon,group.avg_no_target_wait,"o-",label="未出现目标")
    axes[0].plot(group.horizon,group.avg_with_target_wait,"o-",label="有目标仍未入场")
    axes[0].set(xlabel="观察会话数",ylabel="平均等待会话数"); axes[0].legend(frameon=False)
    group=cash.query("cohort == 'month' and horizon == 250 and (method == 'ideal' or (capital == 1000 and method == 'down'))")
    for name,x in group.groupby(["method","scheme"]):
        if name[1] in ("A","D","E"):
            axes[1].plot(x.cash_rate,x.median_delta_vs_zero,"o-",label=f"{name[0]} · {name[1]}")
    axes[1].set(xlabel="假设现金年率",ylabel="同起点收益增量中位数")
    axes[1].xaxis.set_major_formatter(PercentFormatter(1)); axes[1].yaxis.set_major_formatter(PercentFormatter(1))
    axes[1].legend(frameon=False,fontsize=8,ncol=2)
    save(fig,"wait_and_cash")

    keys=["capital","minimum","commission_bp","duration","policy"]
    a=rounding.query("method == 'down'").merge(rounding.query("method == 'min_error'"),on=keys,suffixes=("_down","_min"))
    compared=a.query("policy == 'replace'")
    fig,ax=plt.subplots(figsize=(8.4,4),layout="constrained")
    for color,(m,x) in zip(colors,compared.groupby(["minimum","commission_bp"])):
        ax.scatter(x.mean_path_error_min-x.mean_path_error_down,
                   (x.commission_min-x.commission_down)/x.capital,alpha=.72,s=18,
                   color=color,label=f"最低 {m[0]} 元 · {m[1]+2} bp")
    ax.axhline(0,color="gray",lw=.7); ax.axvline(0,color="gray",lw=.7)
    ax.set(xlabel="最小误差法 − 向下取整 · 平均权重误差",ylabel="佣金差／模拟初始本金")
    ax.xaxis.set_major_formatter(PercentFormatter(1)); ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.legend(frameon=False,fontsize=8)
    save(fig,"rounding_cost_error")

    fig,axes=plt.subplots(1,2,figsize=(10,3.8),layout="constrained")
    singles=delay[delay.group.eq("single")]
    for color,(date,x) in zip(colors,singles.groupby("original_date")):
        for axis,key in zip(axes,("cagr_delta","worst_relative_loss")):
            axis.plot(x.delay,x[key],"o-",color=color,label=str(date.date()))
    for axis,title in zip(axes,("期末年化收益差","期间最大相对损失")):
        axis.axhline(0,color="gray",lw=.7); axis.set(xlabel="额外可成交会话数",ylabel=title)
        axis.yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].legend(frameon=False,fontsize=8)
    save(fig,"single_event_delays")

    fig,axes=plt.subplots(2,1,figsize=(10,5.3),sharex=True,layout="constrained")
    for axis,(scenario,title) in zip(axes,(("ideal-100000-0-3","理想小数份额"),("down-1000-5-3","1,000 元 · 最低佣金 5 元 · 向下取整"))):
        for color,n in zip(colors,(5,20,40,60)):
            x=paths[paths.curve_id.eq(f"{scenario}-{n}-lock")]
            axis.plot(x.date,x.q,color=color,label=f"{n} 日",lw=1.3)
        axis.axhline(1,color="gray",lw=.7); axis.set_ylabel("相对净值"); axis.set_title(title)
    axes[0].legend(frameon=False,ncol=4)
    save(fig,"full_relative_paths")

    fig,axes=plt.subplots(2,1,figsize=(10,5),sharex=True,layout="constrained")
    for color,(date,x) in zip(colors,trace.query("method == 'ideal' and duration == 60").groupby("event")):
        xx=np.arange(1,len(x)+1)
        axes[0].plot(xx,x.q,color=color,label=str(date.date()))
        axes[1].plot(xx,x.target_exposure_difference,color=color)
    axes[0].axhline(1,color="gray",lw=.7); axes[1].axhline(0,color="gray",lw=.7)
    axes[0].set_ylabel("相对立即执行净值"); axes[1].set_ylabel("目标资产权重差")
    axes[1].set_xlabel("克隆后会话"); axes[1].yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].legend(frameon=False,ncol=4)
    save(fig,"paired_event_exposure")

    ideal_m=entry.query("cohort == 'month' and horizon == 250 and method == 'ideal'").set_index("scheme")
    mini=monthly[monthly.capital.eq(1000)].set_index("scheme")
    best_effort=entry.query("cohort == 'month' and horizon == 250 and method == 'min_error' and capital == 1000 and minimum == 5").set_index("scheme")
    entry_rows="\n".join(f"| {s} | {pct(ideal_m.loc[s,'median_return'])} | {pct(mini.loc[s,'median_return'])} | "
        f"{pct(best_effort.loc[s,'median_return'])} | {int(mini.loc[s,'initial_zero'])} | {pct(mini.loc[s,'avg_initial_utilization'])} |"
        for s in "ABCDEF")
    common=convergence.query("capital == 1000 and minimum == 5 and method == 'down' and shared_target_seen")
    common_median=common.shared_target_error.median()
    common_cash=common.post_target_cash_weight.median()
    common_dif=common.weight_gap_vs_continuous.median()
    cash_a=cash.query("cohort == 'month' and method == 'ideal' and horizon == 250 and scheme == 'A'").sort_values("cash_rate")
    c0,c3=cash_a.iloc[0],cash_a.iloc[-1]
    interest_row=cash_full.query("method == 'ideal' and duration == 1 and cash_rate == .03").iloc[0]
    small_cash=cash_full.query("method == 'down' and capital == 1000 and duration == 60 and cash_rate == .03").iloc[0]
    improved=(compared.mean_path_error_min<compared.mean_path_error_down-1e-10)
    pay_more=(compared.commission_min>compared.commission_down+1e-8)
    tiny=rounding.query("capital == 1000 and minimum == 5 and commission_bp == 3 and duration in [1,60] and policy == 'replace'")
    cost_rows="\n".join(f"| {r.method} | {r.duration} | {r.legs} | {r.zero_steps} | {r.commission:.2f} | "
        f"{pct(r.mean_path_error)} | {pct(r.max_terminal_error)} |" for r in tiny.itertuples())
    delay_rows=[]
    for date,table in singles.groupby("original_date"):
        worst=table.sort_values("cagr_delta").iloc[0]
        best=table.sort_values("cagr_delta").iloc[-1]
        delay_rows.append(f"| {date.date()} | {pp(worst.cagr_delta)} | {worst.delay} | "
                          f"{pp(best.cagr_delta)} | {pct(table.worst_relative_loss.min())} |")
    delay_md="\n".join(delay_rows)
    risk_i=risk.query("policy == 'replace' and method == 'ideal' and commission_bp == 3 and duration > 1")
    risk_r=risk.query("policy == 'replace' and method != 'ideal' and duration > 1")
    i=risk_i.loc[risk_i.worst_relative_loss.idxmin()]
    r=risk_r.loc[risk_r.worst_relative_loss.idxmin()]
    events=pairs.query("method == 'ideal' and commission_bp == 3 and policy == 'replace' and window == 'migration'")
    worst_event=events.loc[events.worst_relative_loss.idxmin()]
    kth=night.loc[night.prior_boundary_excess.idxmax()]
    max_error=max(x["additional_max_nav_error"] for x in frozen["results"].values())
    text=f"""# 5.3-B 执行可行性补充研究

冻结主版本 **rotation-75-stage3-frozen-v1**，行情截至 **2026-12-04**。本次研究复用已归档行情与信号，检验小额、取整、延迟及分批在历史模拟中的影响。原 5.3 与本补充实验一起等待 GPT 综合正式审查。

## 1. 小本金改变了哪些入场结果

下表使用 83 个具有完整 250 会话观察期的月度首个共同可交易日起点。整数例为 1,000 元、最低佣金 5 元。佣金为 3 bp、滑点 2 bp。两个 ETF 使用原始开收盘；公司行动先调整已持股份并把现金股息入账，仍用 5.1 的整手与零股规则。

| 入场方式 | 理想收益中位数 | 向下取整 | 最小误差 | 向下取整初始零成交次数 | 向下取整初始平均资金利用率 |
| --- | ---: | ---: | ---: | ---: | ---: |
{entry_rows}

A 等到共同目标，B 复制冻结账本上一收盘的实际权重，C 复制此前最近已执行目标，D 初始等权，E/F 分别单持创业板/红利低波。B 的开盘交易使用之前收盘的权重意图和当时开盘价。当天已有冻结成交时六种方案都接收该目标。无目标、已有目标却买不起整手、可以下单但取整结果为零，以及成交后持有余现分别记录。未满期限的样本计入右截尾；季度与年度是月度队列子集。不同起点共享市场行情。

经历共同目标只说明接收到相同指令。上例所有可观察共享目标的方案起点中，到期权重误差中位数 **{pct(common_median)}**，余现权重 **{pct(common_cash)}**，与连续运行同档组合的权重差中位数 **{pct(common_dif)}**。误差含现金，等于三项权重差绝对值之和的一半。净值比是累积路径，受过往暴露和费用影响，另存共同目标日及观察终点。

![本金与入场](charts/entry_by_capital.png)

## 2. 现金利息缓冲的量级

每会话利率为 (1+r)^(1/252)−1。只对之前收盘已持现金于本次开盘前计息，首日入金不计息，买入资金当日从开盘后获得 ETF 收益。分红及成交留存现金从下一会话开始获得现金利息。所有表中的 0/1/2/3% 都是假设。

理想 A 的月度 250 日收益中位数由 **{pct(c0.median_return)}** 变为 **{pct(c3.median_return)}**。同一日期成对比较，中位增量为 **{pp(c3.median_delta_vs_zero)} 个百分点**；这部分是现金收益，市场未暴露期间错过的收益或回避的亏损需看与同时段其他方案的差。冻结理想组合 3% 情景的首次建仓前计息为 **{interest_row.pre_entry_interest:,.2f} 元**。1,000 元、最低 5 元、60 日分批的同假设全期利息为 **{small_cash.total_interest:.2f} 元**，分批期间为 **{small_cash.during_migration_interest:.2f} 元**。逐期现金贡献与因利息改变合法订单而出现的期末净值变化分别报告。

![等待与现金收益](charts/wait_and_cash.png)

## 3–4. 取整改善与分批额外成本

最小误差法保留 5.1 的两资产整数格、费用分段和合法股数，迁移途中把计划现金列为第三个目标权重。只看在历史目标间隔中等价的替换机制，{len(compared)} 个成对设置里有 {int(improved.sum())} 个降低整个实际迁移的平均误差，其中 {int((improved&pay_more).sum())} 个同时提高累计佣金。当前步骤可用最精确份额，不同方法随后持仓和现金产生新的状态，不能推导整段每一步都更精确。

| 1,000 元、最低 5 元 | 日数 | 成交腿 | 零成交步 | 总佣金／元 | 平均路径误差 | 最大到期误差 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{cost_rows}

每笔最低佣金乘以实际发生的腿数，小额交易因固定金额而具有较高单位成本；比例费用及滑点随总成交额变化。同档一次性对照、计划执行到期和达到 1/5/10 个百分点误差容差分别记录。历史没有 60 日内目标冲突，锁定和替换在历史路径一致，冲突按构造测试核对。

![取整费用和误差](charts/rounding_cost_error.png)

## 5. 哪些事件对单独延迟敏感

四次冻结开盘逐个延后，其他目标保留原开盘。表内最大损失以相对于立即执行的净值比减 1 计算。整体延迟六组作为对照。延迟跳过停牌，可跨月，只有在延迟开盘前已有较新确认才取消旧目标。样本外的预定执行单列。目标资产相对涨幅为两只 ETF 复权开盘变化率的比值减一，正值对应目标方向等待期间变贵。目标 ETF 自身下跌则可能伤害已持暴露；这两类价格风险分别记录，实际原始开盘另列。

| 目标日期 | 最差年化差／百分点 | 对应延迟会话 | 最好年化差／百分点 | 最大相对损失 |
| --- | ---: | ---: | ---: | ---: |
{delay_md}

有些历史延迟代替了较差的即时价格，有些错过了价格变化。所有时长按预登记保留，历史变动不能当作开盘时已知。

![逐事件延迟](charts/single_event_delays.png)

## 6–7. 分批的相对路径风险

Qₜ 等于分批净值除以同档立即执行净值。最低 Q 相对 1 的差衡量最多一度落后多少；相对最大回撤以 Q 的历史高点为分母，两者可显著不同。落后时长统计 Q<1 的总会话和最长连续段。全期理想标准费率路径最大相对损失为 **{pct(i.worst_relative_loss)}**（{i.duration} 日），整数固定设置中观察到 **{pct(r.worst_relative_loss)}**（{r.capital:,} 元、最低 {r.minimum} 元、{r.method}、{r.duration} 日）。

单事件从同档一次性组合的上一收盘份额与现金克隆。每组比较迁移期、迁移之后及 20/60/120 日。标准费下理想单事件迁移最深相对损失为 **{pct(worst_event.worst_relative_loss)}**（{worst_event.event.date()}，{worst_event.duration} 日）。目标资产的低初始暴露减少了即时冲击敞口，但增加目标上涨时等待损失的可能；最终涨跌、交易腿与现金路径同时变化。日线可核查权重和成本模型，缺少订单簿深度、实际市场冲击与成交质量证据。

![全期相对净值](charts/full_relative_paths.png)

![单事件暴露差](charts/paired_event_exposure.png)

## 8–10. 复跑、证据边界及后续约束

原 5.3 在独立输出目录复跑，**{int(audit.passed.sum())}/{len(audit)} 项**表格与独立交叉核对通过，最大新增逐日净值误差 **{max_error:.3g} 元**。月度等待样本、两套信号、关键错误情景与四个真实目标的冻结结果得到重现。原归因把成交日整天计入新阶段，成交前隔夜由旧持仓承担、成交成本和当日日内计入新段后，关键阶段超额贡献从 **{pct(kth.share_of_net_excess_prior)}** 变为 **{pct(kth.share_of_net_excess_split)}**，两种分法全期损益相同。此复跑属于 Codex 内部复核。

可工程核验的是股数、现金、费用、已知开盘、归因加总及路径配对；比较结果复用同一市场历史且只有四个目标。点时可得的共同可交易日与到场成交能力仍是假设；现金收益、费用变化和事后延迟属于敏感性研究。可留给后续组合研究和资金管理体系的输入，是目标与实际权重间距、可用资金与整手、固定费占比、可能的调仓等待、相对于立即成交的机会成本以及对流动性和成交质量的观测需求。研究不改变冻结信号。

[结果索引与复现](README.md) · [实施差异](实施差异与遗留问题.md) · [复核明细](original_execution_recheck.csv)
"""
    (out/"5.3补充研究报告.md").write_text(text,encoding="utf-8")
