"""Reproduce the C-R1 point-price allocation checks. No backtest or network."""
import argparse
import csv
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
EVIDENCE = REPO / "project/results_stage6/portfolio_feasibility/tool_evidence.csv"
CAPITALS = (500, 1000, 1500, 3000, 7500, 20000, 50000, 100000)
NAMES = ("小额起步", "初步积累", "基础股债", "工具比较", "风格选择", "资金维护", "期限选择", "结构复核")
ASSETS = {
    "dividend": ("红利低波", "512890", "007467", "#b34e41"),
    "growth": ("创业板", "159915", "004744", "#e5a352"),
    "bond_short_policy": ("短期政金债", None, "007365", "#49827a"),
    "bond_mid_gov": ("中期国债", "511010", None, "#335b80"),
}
BASE = {"dividend": 50, "bond_short_policy": 50}
STYLE = {"dividend": 40, "growth": 10, "bond_short_policy": 50}
DURATION = {"dividend": 40, "growth": 10, "bond_short_policy": 20, "bond_mid_gov": 30}
ROUTES = {"A": (BASE,) * 8, "B": (BASE,) * 4 + (STYLE,) * 2 + (DURATION,) * 2}
MODES = ("理想", "场外条件", "场内整数", "混合条件")
LOT = 100
BROKER = D("0.0003")
MIN_FEE = D("5")
SLIPPAGE = D("0.0002")
ZERO = D(0)


def tool_data():
    with EVIDENCE.open(encoding="utf-8-sig", newline="") as source:
        return {row["code"]: row for row in csv.DictReader(source)}


def etf_cost(value):
    if not value:
        return ZERO, ZERO
    return max(MIN_FEE, value * BROKER), value * SLIPPAGE


def order(budget, price):
    lot_value = price * LOT
    lots = int(budget // lot_value)
    while lots and lot_value * lots + sum(etf_cost(lot_value * lots)) > budget:
        lots -= 1
    value = lot_value * lots
    commission, slippage = etf_cost(value)
    return lots * LOT, value, commission, slippage


def simulate(capital, targets, mode, evidence):
    if sum(targets.values()) != 100:
        raise ValueError("The allocation must add to 100 percent")
    legs = []
    for asset, pct in targets.items():
        name, etf, otc, _ = ASSETS[asset]
        budget = D(capital * pct) / 100
        code = None
        shares = lot_cost = None
        commission = slippage = entry_fee = ZERO
        if mode == "理想":
            net, status = budget, "连续理论"
        else:
            use_etf = mode == "场内整数" or (mode == "混合条件" and etf is not None)
            code = etf if use_etf else otc
            if not code:
                net, status = ZERO, "无同敞口已建模工具"
            elif use_etf:
                price = D(evidence[code]["price"])
                lot_cost = price * LOT + sum(etf_cost(price * LOT))
                shares, net, commission, slippage = order(budget, price)
                status = "历史算例可覆盖" if shares else "该目标预算不足一手"
            else:
                entry_rate = D(evidence[code]["entry_rate"])
                net = budget / (1 + entry_rate)
                entry_fee = budget - net
                status = "条件覆盖（最低额、精度、限额、确认及赎回待核）"
        fees = commission + slippage + entry_fee
        legs.append(dict(name=name, target=pct, budget=budget, code=code, shares=shares,
                         lot_cost=lot_cost, net=net, fees=fees, commission=commission,
                         slippage=slippage, entry_fee=entry_fee,
                         cash=budget - net - fees, status=status))
    cash = sum(row["cash"] for row in legs)
    fees = sum(row["fees"] for row in legs)
    portfolio = D(capital) - fees
    coverage = sum(row["net"] > 0 for row in legs)
    l1 = sum(abs(row["net"] / capital * 100 - row["target"]) for row in legs)
    return dict(legs=legs, cash=cash, fees=fees, portfolio=portfolio, coverage=coverage,
                l1=l1, l1_cash=l1 + cash / capital * 100)


def report(destination):
    evidence = tool_data()
    header = """# 八阶段本金可行性数表

每笔初始建仓单独使用自己的目标预算，不挪用其他资产的未用预算。总本金以人工场景的历史里程碑金额代入。日期为 2026-12-04 的冻结点价。100 份一手。场内费用采用名义成交金额，佣金 3 bp、最低 5 元、滑点 2 bp，仅在成交时收费。场外全额按渠道接受相应金额及确认的条件演算，使用三只代表 C 类的零前端费。场外费用及份额精度、最低额、限额、净值确认、赎回费和到账规则以实际核验为准。没有用净值换算场内份额，也未为场外虚构净值或实际份额。持有期内扣成本、卖出费、实时价差、折溢价均未计入建仓表。

配置误差以初始预算为分母。L1 为各目标资产实际金额权重相对目标的绝对偏差加总，L1含现金另加剩余现金的权重。净资产中的权重另列，以扣建仓费后的净值为分母。覆盖指取得正敞口的目标资产数量。足额覆盖仍可能有明显金额偏差。场外及混合的覆盖数字依赖列明的假设，所有渠道实际可用性均待核。

| 工具样本 | 类型 | 历史报价或前端费 | 份额单位或渠道最低额 | 其他条件 |
| --- | --- | ---: | --- | --- |
"""
    lines = [header.rstrip()]
    for asset, (name, etf, otc, _) in ASSETS.items():
        if etf:
            price = D(evidence[etf]["price"])
            one = price * LOT + sum(etf_cost(price * LOT))
            lines.append(f"| {name} {etf} | ETF | {price} 元/份 | 100 份，含费用一手 {one:.4f} 元 | 券商费率和当时真实成交均未核 |")
        if otc:
            service = D(evidence[otc]["service_rate"]) * 100
            lines.append(f"| {name} {otc} | C 类场外 | 0% 标准前端费 | 待核实际渠道最低额 | 年销售服务费 {service:.2f}% 已列为份额持续成本，费用进净值，不在本表重复扣减 |")
    lines.append("\n[价格、规则及费用来源](../../project/results_stage6/portfolio_feasibility/tool_evidence.csv) · [前序可行性研究](../6.3.3-B/6.3.3-B本金与资产配置能力研究报告.md)")
    lines.append("\n## 16 个目标与四种实现情景")
    lines.append("\n| 路线 | 阶段 | 本金（元） | 情景 | 覆盖 | 模型渠道数 | 建仓费（元） | 余现金（元） | L1（百分点） | L1含现金（百分点） |")
    lines.append("| --- | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |")
    details = []
    for route, stages in ROUTES.items():
        for index, (capital, target) in enumerate(zip(CAPITALS, stages), 1):
            for mode in MODES:
                result = simulate(capital, target, mode, evidence)
                coverage = result["coverage"]
                tags = set()
                for leg in result["legs"]:
                    if leg["code"] and leg["net"]:
                        tags.add(evidence[leg["code"]]["kind"])
                    details.append((route, index, mode, capital, result, leg))
                channel_count = str(len(tags)) if mode != "理想" else "—"
                lines.append(f"| {route} | S{index} | {capital:,} | {mode} | {coverage}/{len(target)} | {channel_count} | "
                             f"{result['fees']:.2f} | {result['cash']:.2f} | {result['l1']:.2f} | {result['l1_cash']:.2f} |")
    lines.extend([
        "\n## 分资产预算、成交和权重",
        "\n理论或场外金额模型的份额列标为「—」。场内预算不足但有对应候选时显示 0 份。费用显示两位小数，内部使用十进制定点计算，不按显示值向下或向上取整。",
        "\n| 路线阶段 | 情景 | 资产 | 工具 | 目标金额/权重 | 场内份额 | 实际净投资 | 实际预算权重 | 建仓后净值权重 | 佣金／滑点／申购费（元） | 余现金（元） | 状态 |",
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | --- |",
    ])
    for route, index, mode, capital, result, leg in details:
        shares = "—" if leg["shares"] is None else str(leg["shares"])
        lines.append(f"| {route}-S{index} | {mode} | {leg['name']} | {leg['code'] or '—'} | "
                     f"{leg['budget']:,.2f} / {leg['target']}% | {shares} | {leg['net']:,.2f} | "
                     f"{leg['net']/capital:.2%} | {leg['net']/result['portfolio']:.2%} | "
                     f"{leg['commission']:.2f}／{leg['slippage']:.2f}／{leg['entry_fee']:.2f} | "
                     f"{leg['cash']:,.2f} | {leg['status']} |")
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")


def plots(output, font_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties, fontManager
    from matplotlib.patches import Patch

    fontManager.addfont(font_path)
    plt.rcParams["font.family"] = FontProperties(fname=font_path).get_name()
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(11, 7), layout="constrained")
    fig.suptitle("八阶段标准配置候选（目标权重）", fontsize=20, fontweight="bold")
    for ax, (route, data), title in zip(axes, ROUTES.items(), ("A 稳健简化型", "B 渐进扩展型")):
        base = [0] * 8
        for asset, (name, _, _, color) in ASSETS.items():
            pieces = [row.get(asset, 0) for row in data]
            ax.bar(range(8), pieces, bottom=base, color=color, width=.73)
            for x, (low, height) in enumerate(zip(base, pieces)):
                if height:
                    ax.text(x, low + height / 2, f"{height}%", ha="center", va="center", color="white", fontsize=10, fontweight="bold")
            base = [low + height for low, height in zip(base, pieces)]
        ax.axhline(50, color="#213045", linewidth=1, linestyle=":")
        ax.set(ylim=(0, 102), yticks=(0, 25, 50, 75, 100), yticklabels=("0%", "25%", "50%", "75%", "100%"))
        ax.set_title(title, loc="left", fontsize=13)
        ax.spines[["top", "right"]].set_visible(False)
    axes[-1].set_xticks(range(8), [f"S{i}\n{value:,} 元" for i, value in enumerate(CAPITALS, 1)])
    handles = [Patch(color=tool[-1], label=tool[0]) for tool in ASSETS.values()]
    handles += [Patch(color="#8e6fad", label="黄金（分支）"), Patch(color="#9ca4ae", label="现金（备选）"),
                Patch(color="#79a3be", label="海外权益（待证）")]
    fig.legend(handles=handles, loc="outside lower center", ncols=4, frameon=False)
    fig.savefig(output / "标准配置成长路线.png", dpi=155)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(12, 6.8), layout="constrained")
    ax.set(xlim=(0, 12), ylim=(0, 8))
    ax.axis("off")
    ax.text(.25, 7.6, "历史成就、配置主线与可选研究", fontsize=20, weight="bold", color="#213045")
    ax.text(.25, 7.08, "历史净投入记录在同一条主线上。当前能力和实际启用分别判断。", fontsize=12)
    for i, capital in enumerate(CAPITALS, 1):
        x = .9 + (i - 1) * 1.45
        ax.text(x, 6.29, f"S{i}\n{capital:,} 元", ha="center", va="center", fontsize=10,
                bbox=dict(boxstyle="round,pad=.42", facecolor="#e5ecef", edgecolor="#c6d2dc"))
        if i < 8:
            ax.annotate("", xy=(x + 1.02, 6.29), xytext=(x + .48, 6.29),
                        arrowprops=dict(arrowstyle="->", color="#74818c"))
    ax.text(.25, 5.19, "A  两类股债长期维持", color="#2f605e", fontsize=13, weight="bold")
    ax.text(.25, 4.64, "B  S1–S4基础股债   ·   S5–S6权益风格扩展   ·   S7–S8债券期限分层", color="#37556e", fontsize=13, weight="bold")
    ax.axhline(4.16, xmin=.03, xmax=.97, color="#ccd8e1")
    ax.text(.25, 3.72, "可选分支  ·  达到自身条件才进入讨论", fontsize=12, weight="bold")
    labels = ("长期简单股债", "国内成长", "国内宽基", "黄金替换", "海外待核", "冻结轮动", "主动简化")
    for i, name in enumerate(labels):
        row, col = divmod(i, 4)
        ax.text(1.65 + 2.85 * col, 3.03 - row * .75, f"CR1-F{i+1}  {name}", ha="center", va="center",
                fontsize=10, bbox=dict(boxstyle="round,pad=.45", facecolor="#f6f0e8", edgecolor="#dccdbb"))
    ax.text(.25, 1.3, "独立判断  ·  可用资金、现有持仓、费用、工具、知识及管理能力", fontsize=12, color="#213045")
    ax.text(.25, .71, "单独确认实际启用  ·  保持原配置、主动简化或暂停，也可以保留已经获得的历史成就。", fontsize=11)
    fig.savefig(output / "主线与可选分支.png", dpi=155)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE)
    parser.add_argument("--font", default="C:/Windows/Fonts/msyh.ttc")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report(args.output / "八阶段本金可行性数表.md")
    plots(args.output, args.font)
