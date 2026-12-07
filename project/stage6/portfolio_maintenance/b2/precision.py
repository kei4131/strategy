"""Synthetic rounding and commission alternatives, separate from booked evidence."""
from .contract import CENT, Invalid, Q, ZERO, value


def rounded(amount, step=CENT, mode="half_up"):
    amount, step = value(amount), value(step, positive=True)
    units, residual = divmod(amount, step)
    if mode not in ("half_up", "down"):
        raise Invalid("unsupported rounding mode")
    return (units + (mode == "half_up" and 2 * residual >= step)) * step


def commissions(amounts, rate, minimum, confirmed, *, mode="half_up"):
    amounts = [value(x, positive=True) for x in amounts]
    rate, minimum, confirmed = value(rate), value(minimum), value(confirmed)
    individual = sum((rounded(max(minimum, n * rate), mode=mode) for n in amounts), ZERO)
    aggregate = (rounded(max(minimum, sum(amounts) * rate), mode=mode) if amounts else ZERO)
    return aggregate, individual, confirmed


def gross_amount(units, price, evidence, mode):
    exact = units * price
    if mode is None and evidence != exact or mode is not None and evidence != rounded(exact, mode=mode):
        raise Invalid("confirmed gross does not reconcile to execution price and rounding")
    return evidence
