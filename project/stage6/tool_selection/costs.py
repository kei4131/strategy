"""Zero-gross-return fee sensitivity, separate from net NAV comparisons."""
from decimal import Decimal as D

DAYS = (6, 7, 29, 30, 90, 179, 180, 364, 365, 730, 1095, 1825)
BP = D(10000)


def holding_charge(value, annual_bp, days, basis):
    if basis == "already_net":
        return D(0)
    if basis != "zero_gross":
        raise ValueError("Unknown valuation basis")
    return value * (1 - (1 - D(annual_bp) / BP) ** (D(days) / 365))


def otc(budget, days, tool, scale):
    requirement = tool["channel_minimum_cny"]
    if tool["account_available"] is False or (requirement is not None and budget < requirement):
        return result(budget, D(0), D(0), D(0), D(0), D(0), None, "unavailable")
    if tool["entry_bp"] is None or not tool["redemption_steps"]:
        raise ValueError("Missing expense input")
    front = D(tool["entry_bp"]) / BP * scale
    redemption = D(max((k for k in tool["redemption_steps"] if k[0] <= days))[1]) / BP
    nominal = budget / (1 + front)
    common_fees = tool["management_bp"] + tool["custody_bp"]
    # Underlying ETF fee applies to the invested portion; the matching
    # management/custody fees on that portion are exempt at linkage level.
    effective = common_fees + tool["service_bp"]
    held = holding_charge(nominal, effective, days, "zero_gross")
    sell = (nominal-held)*redemption
    return result(budget, nominal, budget-nominal, held, sell, D(0), None, "conditional_amount_math_only")


def etf(budget, days, tool, price, floor, order):
    shares, nominal, commission, slip = order(budget, price, floor)
    if not shares:
        return result(budget, D(0), D(0), D(0), D(0), D(0), 0, "below_historical_lot")
    held = holding_charge(nominal, tool["management_bp"]+tool["custody_bp"], days, "zero_gross")
    at_exit = nominal - held
    sell_commission = max(floor, at_exit * D(".0003"))
    sell_slip = at_exit * D(".0002")
    return result(budget, nominal, commission, held, sell_commission, slip+sell_slip, shares,
                  "historical_point_only", buy_slip=slip)


def result(budget, nominal, buy, holding, sell, slippage, shares, status, buy_slip=D(0)):
    paid = nominal + buy + buy_slip
    remaining = budget - paid
    exit_value = nominal - holding - sell - (slippage-buy_slip)
    total = buy+holding+sell+slippage
    if min(nominal,remaining,exit_value)<0 or abs(remaining+exit_value+total-budget)>D("1e-20"):
        raise ValueError("Cash does not reconcile")
    return dict(budget=budget, payment=paid, nominal=nominal, shares=shares, entry_fee=buy,
                entry_slippage=buy_slip, holding_fee=holding, exit_fee=sell, exit_slippage=slippage-buy_slip,
                unused=remaining, exit_proceeds=exit_value, cost_total=total,
                cost_over_budget=total/budget, cost_over_nominal=total/nominal if nominal else None,
                target_net_fraction=nominal/budget, status=status)
