"""Conditional, reproducible costs and tool feasibility. No trading integration."""
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal as D
import json
import runpy

from acquire import ROOT
from nav import read_csv, write_csv

ZERO = D(0)
SOFT, HARD = D(".005"), D(".01")
BROKER, EXECUTION = D(".0003"), D(".0002")
TERMS = ROOT / "project/stage6/tool_selection/tools.json"
ROUTES = ROOT / "06-第六阶段/6.3.4-C-R1/check_feasibility.py"
QUOTES = ROOT / "project/results_stage6/tool_selection/market_point_and_volume.csv"
FORTABLE = {
    "dividend": ("512890", "007466", "007467"),
    "growth": ("159915", "110026", "004744"),
    "bond_short_policy": ("007364", "007365"),
    "bond_mid_gov": ("511010", "001512"),
}
MID_OTC = dict(entry_bp=80, management_bp=15, custody_bp=5, service_bp=0,
               redemption_steps=[[0,150],[7,10],[365,5],[730,0]])
PAIR = (("007364", "007365"), ("007466", "007467"), ("110026", "004744"))
# Historical manager prospectus confirms 1 CNY for short-policy online/agent
# subject to agent rules. Other OTC minima are conditional sensitivity anchors.
DAYS = (6, 7, 29, 30, 90, 179, 180, 364, 365, 366, 729, 730, 731)
ADD = (50, 100, 200, 500, 1000)


def band(ratio):
    if ratio is None:
        return "unknown"
    if ratio <= SOFT:
        return "ordinary_cost_pass"
    if ratio <= HARD:
        return "independent_exception_required"
    return "ordinary_cost_block"


def etf_entry(budget, price, minimum, lot=100, broker=BROKER, execution=EXECUTION):
    if budget < 0 or price <= 0 or minimum < 0 or lot <= 0:
        raise ValueError("Invalid ETF order assumptions")
    unit = price * lot
    fixed_capacity = (budget-minimum) / (unit * (1 + execution))
    variable_capacity = budget / (unit * (1 + broker + execution))
    lots = max(0, int(min(fixed_capacity, variable_capacity).to_integral_value(rounding=ROUND_FLOOR)))
    notional = unit * lots
    commission = max(minimum, notional * broker) if lots else ZERO
    impact = notional * execution
    return lots*lot, notional, commission, impact, budget-notional-commission-impact


def etf_threshold(price, minimum, limit):
    unit = price * 100
    if BROKER + EXECUTION > limit or EXECUTION >= limit:
        raise ValueError("No eligible lot regardless of size")
    lots = max(1, int((minimum / (unit * (limit-EXECUTION))).to_integral_value(rounding=ROUND_CEILING)))
    amount = unit * lots
    return amount + max(minimum, amount * BROKER) + amount * EXECUTION


def front_rate(code, amount, first_band):
    if code == "007364" and amount >= 1_000_000:
        return (ZERO, D(1000)) if amount >= 5_000_000 else (D(".002"), ZERO)
    if code == "001512" and amount >= 1_000_000:
        if amount >= 5_000_000:
            return ZERO, D(1000)
        return (D(".003") if amount >= 2_000_000 else D(".005"), ZERO)
    if code == "110026" and amount >= 1_000_000:
        if amount >= 10_000_000:
            return ZERO, D(1000)
        return (D(".001") if amount >= 5_000_000 else D(".005"), ZERO)
    if amount >= 1_000_000:
        raise ValueError("Higher fund amount tiers outside verified model")
    return first_band, ZERO


def fund_entry(code, budget, minimum, first_band, discount):
    if budget < 0 or first_band < 0 or not ZERO <= discount <= 1:
        raise ValueError("Invalid OTC assumptions")
    if minimum is None:
        return None
    if budget < minimum:
        return ZERO, ZERO, budget
    rate, fixed = front_rate(code, budget, first_band)
    net = (budget - fixed) / (1 + rate * discount)
    return net, budget - net, ZERO


def redemption_rate(holding_days, steps):
    if holding_days < 0 or not steps or steps[0][0] != 0:
        raise ValueError("Invalid redemption schedule")
    return D(next(bp for day, bp in reversed(steps) if day <= holding_days)) / 10000


def cycle(code, budget, tool, days, discount, service_cap=None, *, net_nav=False):
    net, entry, _ = fund_entry(code, budget, D(1), D(tool["entry_bp"])/10000, discount)
    # Linear, flat asset-value isolation over ACT/365; no cash-flow or performance forecast.
    # For a linked fund the combined target ETF and residual fee layers are described
    # in the contract, not independently added on top of these common reference rates.
    fund_cost = net * D(tool["management_bp"] + tool["custody_bp"]) * days / 3650000
    service_days = days if service_cap is None else min(days, service_cap)
    service = net * D(tool["service_bp"]) * service_days / 3650000
    if net_nav:
        fund_cost = service = ZERO
    redemption_base = net - fund_cost - service
    redemption = redemption_base * redemption_rate(days, tool["redemption_steps"])
    return net, entry, fund_cost, service, redemption, budget-redemption_base+redemption


def cumulative_gate(costs, initial_notional, updated_notional):
    if min(initial_notional, updated_notional) <= 0:
        return None
    return sum(costs) / min(initial_notional, updated_notional)


def permissions(credited, trading, withdraw):
    # Credited receivable and authorisations are separate observations.
    return (credited and trading is True, credited and withdraw is True)


def entry_row(code, budget, model, prices, tool):
    minimum = reserve = soft = hard = shares = commission = impact = None
    if code in prices:
        minimum = D(model.split("_")[-1])
        price = prices[code]
        shares, net, commission, impact, idle = etf_entry(budget, price, minimum)
        fee = commission + impact
        soft, hard = etf_threshold(price, minimum, SOFT), etf_threshold(price, minimum, HARD)
        scope = "historical_quote_hypothetical_broker"
    else:
        if code in ("007364", "007365"):
            reserve = D(1)
            scope = "prospectus_online_or_agent_lower_bound; current_channel_unknown"
        else:
            reserve = D(1)
            scope = "conditional_CNY1_lower_bound; actual_channel_unverified"
        discount = D(".1") if model == "otc_hypothetical_90pct_discount" else D(1)
        rate = D(tool["entry_bp"])/10000
        net, fee, idle = fund_entry(code, budget, reserve, rate, discount)
        soft = reserve if rate*discount <= SOFT else None
        hard = reserve if rate*discount <= HARD else None
    ratio = fee/net if net else None
    state = band(ratio) if net else "tool_minimum_unmet"
    if code in prices:
        one_lot = price * 100
        reserve = one_lot + max(minimum, one_lot * BROKER) + one_lot * EXECUTION
    return dict(code=code, model=model, budget=budget, minimum_payment=reserve, minimum_commission=minimum,
                minimum_ordinary_soft_budget=soft, minimum_ordinary_hard_budget=hard, shares=shares,
                net_exposure=net, nominal_execution_amount=net if code in prices else None,
                total_payment=net+fee, direct_cost=fee, commission=commission, assumed_spread_slippage=impact,
                idle=idle, fee_to_net=ratio, fee_to_budget=fee/budget if budget else None,
                exposure_shortfall=budget-net, state=state, actual_account_status="unverified",
                calculation_basis=scope)


def analyse(output):
    tools = {t["code"]: t for t in json.loads(TERMS.read_text(encoding="utf-8"))}
    tools["001512"] = MID_OTC
    plan = runpy.run_path(str(ROUTES))
    prices = {r["code"]: D(r["anchor"]) for r in read_csv(QUOTES) if r["end"] == "2026-12-04"}
    initial, additional, correction, costs, paired, years, cash_exec = [], [], [], [], [], [], []
    for route, stages in plan["ROUTES"].items():
        for i, (capital, weights) in enumerate(zip(plan["CAPITALS"], stages), 1):
            for asset, weight in weights.items():
                options = FORTABLE[asset]
                for code in options:
                    models = (("etf_min_0", "etf_min_1", "etf_min_5") if code in prices
                              else ("otc_public_standard", "otc_hypothetical_90pct_discount"))
                    for model in models:
                        for add in (None, *ADD):
                            budget = D(capital if add is None else add) * weight / 100
                            row = entry_row(code, budget, model, prices, tools[code])
                            labels = dict(route=route, stage=f"S{i}", nominal_milestone=capital,
                                          asset=asset, target_weight_pct=weight,
                                          alternative_codes="|".join(c for c in options if c != code),
                                          instrument_context="same_index_link_changes_execution" if asset in ("dividend","growth") else "different_issuer_duration_benchmark_and_otc_execution" if asset == "bond_mid_gov" else "same_fund_share_variant")
                            if add is None:
                                initial.append(labels | row)
                            else:
                                additional.append(labels | dict(new_cash=add) | row)
                        # A representative underweight gap independent of new-contribution split.
                        gap = D(capital) * weight / 100 * D(".1")
                        correction.append(labels | dict(gap_assumption="10% of respective target amount; single buy; no sale") |
                                          entry_row(code, gap, model, prices, tools[code]))
    for code in [c for pair in PAIR for c in pair] + ["001512"]:
        for name, discount in (("standard", D(1)), ("hypothetical_90pct_discount", D(".1"))):
            for cap in (None, 365):
                for days in DAYS:
                    net, front, held, service, exit_fee, total = cycle(code, D(1000), tools[code], days, discount, cap)
                    costs.append(dict(code=code, days=days, channel=name, service_day_cap=cap,
                                      basis="flat economic value; contract snapshot or regulatory cap sensitivity; CNY1000",
                                      paid=1000, net=net, entry=front, holding_reference=held, service=service,
                                      pre_redemption=net-held-service, redemption_fee=exit_fee,
                                      redemption_rate=redemption_rate(days, tools[code]["redemption_steps"]),
                                      total=total, total_to_net=total/net, total_to_paid=total/1000))
    for a, c in PAIR:
        for name, discount in (("standard", D(1)), ("hypothetical_90pct_discount", D(".1"))):
            for cap in (None, 365):
                previous = None
                transitions = []
                for days in range(1, 1826):
                    ca, cc = (cycle(code, D(1000), tools[code], days, discount, cap)[-1] for code in (a,c))
                    sign = "A" if ca < cc else "C" if ca > cc else "equal"
                    if days in DAYS:
                        paired.append(dict(a=a,c=c,days=days,channel=name,service_day_cap=cap,
                                           a_cost=ca,c_cost=cc,a_minus_c=ca-cc,lower_cost=sign))
                    if sign != previous:
                        transitions.append(f"D{days}:{sign}")
                    previous = sign
                years.append(dict(a=a,c=c,channel=name,service_day_cap=cap, horizon_days=1825,
                                  transitions="; ".join(transitions),
                                  crosses="yes" if len(transitions)>1 else "none_within_horizon"))
    for code in ("007364", "007365", "007466", "007467", "110026", "004744", "001512"):
        for batch, (contribution, age) in enumerate(((500, 365), (300, 30), (200,6)), 1):
            net, front, holding, service, fee, total = cycle(code, D(contribution), tools[code], age, D(1))
            cash_exec.append(dict(code=code,batch=batch,paid=contribution,age_natural_days=age,
                                  net=net,front_fee=front,held=holding,service=service,
                                  redemption_fee=fee,redemption_rate=redemption_rate(age,tools[code]["redemption_steps"]),
                                  cycle_cost=total))
    rounds = []
    for code in ("512890", "159915", "511010"):
        for minimum in (D(0), D(1), D(5)):
            for budget in (D(250), D(500), D(1000), D(1500), D(15000), D(30000)):
                shares, notional, commission, impact, idle = etf_entry(budget, prices[code], minimum)
                if not shares:
                    continue
                for days in (7, 30, 365):
                    holding = notional * D(tools[code]["management_bp"] + tools[code]["custody_bp"]) * days / 3650000
                    direct = commission + impact
                    rounds.append(dict(code=code, minimum_commission=minimum, reference_price=prices[code],
                                       quote_date="2026-12-04", funds=budget, days=days, shares=shares,
                                       buy_notional=notional, entry_cost=direct, exit_cost_same_quote=direct,
                                       cash_left=idle, holding_reference=holding, all_direct_cost=2*direct,
                                       protected_cumulative_ratio=cumulative_gate([direct, direct], 2*notional, 2*notional),
                                       combined_cost_to_deployed=(2*direct+holding)/notional,
                                       note="fixed quote; no price forecast; round-trip study only, actual account unknown"))
    write_csv(output, "etf_fee_cycles.csv", rounds)
    for name, rows in (("stage_product_matrix", initial), ("additional_cash", additional),
                       ("correction_gap", correction), ("fund_fee_cycles", costs),
                       ("share_class_comparison", paired), ("fee_crossings", years), ("separate_lots",cash_exec)):
        write_csv(output, f"{name}.csv", rows)
    return len(initial), len(additional), len(correction), len(costs), len(paired)
