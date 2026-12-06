"""Budget accounting, sequential placement and finite mixed integer allocation."""
from dataclasses import dataclass
from math import floor, isclose, isfinite
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from inputs import ETF_PROFILES, FUND_RULES, etf_order, fund_cycle

EPS = 1e-7
REL_TOL = 1e-9


@dataclass(frozen=True)
class Fees:
    etf: str = "base"
    discount: float = 1
    days: int = 365

    def __post_init__(self):
        if self.etf not in ETF_PROFILES or not 0 <= self.discount <= 1 or self.days < 0:
            raise ValueError("invalid fee scenario")

    @property
    def market(self):
        rate_bp, minimum, slip_bp = ETF_PROFILES[self.etf]
        return rate_bp / 10000, minimum, slip_bp / 10000


@dataclass
class Plan:
    buys: dict
    status: str
    solver_gap: float | None = None
    solver_note: str = ''


def validate(weights):
    if not weights or any(not isfinite(w) or w < 0 for w in weights.values()):
        raise ValueError("invalid target weights")
    if not isclose(sum(weights.values()), 1, rel_tol=0, abs_tol=1e-12):
        raise ValueError("target must sum to one")


def value(tool, units):
    return units * tool.lot_value if tool.kind == "etf" else units


def buy_fee(tool, units, fees):
    if units <= 0 or tool.kind == "ideal":
        return 0.
    if tool.kind == "fund":
        return units * FUND_RULES[tool.code]["buy"] * fees.discount
    rate, minimum, slip = fees.market
    amount = value(tool, units)
    return max(amount * rate, minimum) + amount * slip


def cycle_cost(tool, units, fees):
    if units <= 0 or tool.kind == "ideal":
        return 0.
    if tool.kind == "etf":
        return 2 * buy_fee(tool, units, fees)
    rule = FUND_RULES[tool.code]
    return fund_cycle(units + buy_fee(tool, units, fees), fees.days, rule["buy"],
                      rule["red"](fees.days), rule["service"], fees.discount)["all_model_cost"]


def budget_units(tool, budget, fees):
    if budget <= EPS:
        return 0
    if tool.kind == "etf":
        return etf_order(budget, tool.price, *ETF_PROFILES[fees.etf])["lots"]
    if tool.kind == "fund":
        return budget / (1 + FUND_RULES[tool.code]["buy"] * fees.discount)
    return budget


def cost(tools, buys, fees):
    return sum(value(tools[a], u) + buy_fee(tools[a], u, fees) for a, u in buys.items())


def amounts(tools, buys, prior):
    actual = dict(prior)
    for asset, units in buys.items():
        actual[asset] = actual.get(asset, 0) + value(tools[asset], units)
    return actual


def deviations(target, actual):
    return sum(abs(target.get(asset, 0) - actual.get(asset, 0))
               for asset in target.keys() | actual.keys())


def independent(weights, tools, cash, fees):
    return Plan({a: budget_units(t, cash * weights.get(a, 0), fees)
                 for a, t in tools.items() if weights.get(a, 0) > 0}, "independent_budget")


def greedy(weights, tools, cash, fees, prior, total, *, start=None):
    """Strict descent in gross-capital absolute error; all added units share one ticket per tool."""
    goal = {a: total * w for a, w in weights.items()}
    buys = dict(start or {})
    while True:
        free = cash - cost(tools, buys, fees)
        actual = amounts(tools, buys, prior)
        best = None
        for a, tool in tools.items():
            gap = goal.get(a, 0) - actual.get(a, 0)
            if gap <= EPS or free <= EPS:
                continue
            old = buys.get(a, 0)
            add = 1 if tool.kind == "etf" else min(gap, budget_units(tool, free, fees))
            delta_fee = buy_fee(tool, old + add, fees) - buy_fee(tool, old, fees)
            outlay = value(tool, add) + delta_fee
            improvement = gap - abs(gap - value(tool, add))
            if outlay <= free + EPS and improvement > EPS:
                key = (improvement, -outlay, a)
                if best is None or key > best[0]:
                    best = (key, a, old + add)
        if best is None:
            return Plan(buys, "greedy_strict_descent")
        _, a, units = best
        buys[a] = units


class Model:
    def __init__(self):
        self.upper = []
        self.integer = []
        self.rows = []
        self.lower_rows = []
        self.upper_rows = []

    def var(self, upper=np.inf, integer=False):
        idx = len(self.upper)
        self.upper.append(upper)
        self.integer.append(int(integer))
        return idx

    def constrain(self, coefficients, lower=-np.inf, upper=np.inf):
        self.rows.append(coefficients)
        self.lower_rows.append(lower)
        self.upper_rows.append(upper)

    def solve(self, coefficients, *, presolve=True):
        matrix = np.zeros((len(self.rows), len(self.upper)))
        for i, row in enumerate(self.rows):
            for j, value_ in row.items():
                matrix[i, j] = value_
        objective = np.array([coefficients.get(i, 0) for i in range(len(self.upper))])
        return milp(objective, integrality=self.integer,
                    bounds=Bounds(np.zeros(len(self.upper)), self.upper),
                    constraints=LinearConstraint(matrix, self.lower_rows, self.upper_rows),
                    options={"mip_rel_gap": 0., "time_limit": 5., "presolve": presolve})


def optimize(weights, tools, cash, fees, prior, total, *, objective="error", error_cap=None):
    """Minimize one criterion at a time, with exact linear sections for max(minimum, rate*value)."""
    if total <= 0:
        return Plan({}, "zero_total")
    if objective not in {"error", "fee", "cash"} or (objective != "error" and error_cap is None):
        raise ValueError("invalid objective")
    model = Model()
    payment, fee_coefficients, error, positions = {}, {}, {}, {}
    rate, minimum, slip = fees.market
    for asset in sorted(weights.keys() | prior.keys()):
        target = weights.get(asset, 0) - prior.get(asset, 0) / total
        tool = tools.get(asset) if weights.get(asset, 0) > 0 else None
        new_value = {}
        positions[asset] = []
        if tool and tool.kind == "etf":
            lot = tool.lot_value
            max_lots = budget_units(tool, cash, fees)
            low_max = min(max_lots, floor(minimum / (rate * lot))) if rate else max_lots
            regimes = []
            if low_max >= 1:
                regimes.append((1, low_max, slip, minimum))
            if max_lots > low_max:
                regimes.append((low_max + 1, max_lots, slip + rate, 0))
            switches = {}
            for low, high, prop_fee, fixed_fee in regimes:
                n = model.var(high, integer=True)
                y = model.var(1, integer=True)
                model.constrain({n: 1, y: -high}, upper=0)
                model.constrain({n: 1, y: -low}, lower=0)
                switches[y] = 1
                new_value[n] = lot / total
                payment[n] = lot * (1 + prop_fee) / total
                payment[y] = fixed_fee / total
                fee_coefficients[n] = lot * prop_fee / total
                fee_coefficients[y] = fixed_fee / total
                positions[asset].append((n, 1))
            if switches:
                model.constrain(switches, upper=1)
        elif tool:
            unit = model.var(cash / total)
            markup = buy_fee(tool, 1, fees)
            new_value[unit] = 1
            payment[unit] = 1 + markup
            fee_coefficients[unit] = markup
            positions[asset].append((unit, total))
        z = model.var()
        error[z] = 1
        model.constrain({**new_value, z: -1}, upper=target)
        model.constrain({**{i: -v for i, v in new_value.items()}, z: -1}, upper=-target)

    model.constrain(payment, upper=cash / total)
    if error_cap is not None:
        model.constrain(error, upper=error_cap)
    coefficients = {"error": error, "fee": fee_coefficients,
                    "cash": {i: -v for i, v in payment.items()}}[objective]
    result = model.solve(coefficients)
    note = ""
    if result.status not in (0, 1, 2):
        note = "initial_status_" + str(result.status) + ": " + result.message
        result = model.solve(coefficients, presolve=False)
        note += " | retried without presolve: " + result.message
    if result.x is None:
        return Plan({}, {2: "infeasible", 1: "time_limit_no_solution"}.get(result.status, "solver_failed"), solver_note=note or result.message)
    buys = {}
    for a, links in positions.items():
        if not links:
            continue
        units = sum(result.x[i] * scale for i, scale in links)
        if tools[a].kind == "etf":
            units = round(units)
        if units > EPS:
            buys[a] = units
    spend = cost(tools, buys, fees)
    actual_error = deviations({a: w * total for a, w in weights.items()}, amounts(tools, buys, prior))
    # Keep numeric solver output separate from validated feasible allocations.
    if spend - cash > max(EPS, REL_TOL * total) or (error_cap is not None
            and actual_error / total > error_cap + REL_TOL):
        return Plan({}, "solver_solution_constraint_violation")
    status = {0: "optimal_solver_tolerance", 1: "feasible_time_limit"}.get(result.status, "feasible_solver_other")
    return Plan(buys, status, getattr(result, "mip_gap", None), note)
