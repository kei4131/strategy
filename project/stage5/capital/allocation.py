"""Two-ETF orders under the exchange's round-lot and odd-lot constraints."""

import numpy as np

from stage2.engine import rebalance

from .config import MAX_ORDER


TOL = 1e-8


def charges(amount, fees):
    amount = np.asarray(amount)
    commission = np.where(amount > 0, np.maximum(fees.minimum, amount * fees.commission_rate), 0.)
    return commission, amount * fees.slippage_rate


def legal_delta(old, new, lot):
    if lot is None:
        return new >= 0
    if int(old) != old or int(new) != new or new < 0:
        return False
    change = new - old
    if abs(change) > MAX_ORDER:
        return False
    if change >= 0:
        return change % lot == 0
    return (-change) % lot in (0, old % lot)


def score(shares, held, prices, cash, weights, fees):
    delta = (shares - held) * prices
    commission, slippage = charges(np.abs(delta), fees)
    fee = float((commission + slippage).sum())
    left = cash - delta.sum() - fee
    investment = shares * prices
    equity = left + investment.sum()
    error = .5 * (np.abs(investment / equity - weights).sum() + max(0, left) / equity) if equity > 0 else np.inf
    return float(left), float(error), fee


def lattices(old, lot, high):
    """Preserve the old residual or sell all of it alongside zero or more lots."""
    floor = max(0, old - MAX_ORDER)
    top = min(high, old + MAX_ORDER)
    yield old % lot, floor, top
    if old % lot:
        yield 0, floor, min(old, top)


def floor_position(target, old, lot):
    valid = []
    for residue, low, high in lattices(old, lot, target):
        pick = residue + lot * np.floor((high - residue + TOL) / lot)
        if pick >= low:
            valid.append(int(pick))
    return max(valid, default=int(old))


def allocate_down(held, prices, cash, weights, fees, lot):
    budget, _, _, _ = rebalance(held * prices, cash, weights, fees.rate)
    target = np.array([floor_position(value / p, old, lot) for value, old, p in zip(budget, held, prices)])
    while score(target, held, prices, cash, weights, fees)[0] < -TOL:
        options = []
        for i in np.flatnonzero(target > held):
            revised = target.copy()
            revised[i] -= lot
            left, _, _ = score(revised, held, prices, cash, weights, fees)
            shortfall = float(np.abs(revised * prices - budget).sum())
            options.append((shortfall, -left, int(i), revised))
        if not options:
            return held.copy()
        target = min(options, key=lambda x: x[:3])[-1]
    return target


def fee_segments(old, price, fees):
    """Intervals with f(q) = intercept + slope × q, with no fee when q == old."""
    yield old, old, 0., 0.
    rate = price * fees.commission_rate
    slip = price * fees.slippage_rate
    threshold = fees.minimum / rate if rate > 0 else np.inf
    for sign in (-1, 1):
        # Shares are integers, so nonzero differences start at one share.
        pieces = [(1, min(threshold, MAX_ORDER), fees.minimum, slip)]
        if rate > 0:
            pieces.append((max(1, threshold), MAX_ORDER, 0., rate + slip))
        for begin, end, fixed, increment in pieces:
            if end < begin:
                continue
            lo, hi = sorted((old + sign * begin, old + sign * end))
            if hi >= 0:
                yield max(0, lo), hi, fixed - sign * increment * old, sign * increment


def allocate_min_error(held, prices, cash, weights, fees, lot):
    """Minimize post-fee half-L1 weight error over the complete feasible two-ETF grid."""
    nav = cash + float(held @ prices)
    # Enumerate the more expensive asset first to reduce the lattice size.
    if prices[1] > prices[0]:
        return allocate_min_error(held[::-1], prices[::-1], cash, weights[::-1], fees, lot)[::-1]
    upper_first = int(nav / prices[0] + TOL)
    grids = [
        np.arange(residue + lot * int(np.ceil((lo - residue) / lot)), hi + 1, lot, dtype=int)
        for residue, lo, hi in lattices(held[0], lot, upper_first) if lo <= hi
    ]
    if not grids:
        return held.copy()
    first = np.unique(np.concatenate(grids))
    x = first * prices[0]
    fee_first = sum(charges(np.abs(first - held[0]) * prices[0], fees))
    best = None
    # At fixed q0, on each fee interval the error is a quotient of affine
    # functions, hence monotone between target crossings. Probe adjacent
    # lattice points at the crossings and the cash/segment boundaries.
    for seg_lo, seg_hi, offset, slope in fee_segments(held[1], prices[1], fees):
        net = nav - fee_first - offset
        affordable = (net - x) / (prices[1] + slope)
        points = [net * weights[1] / (prices[1] + weights[1] * slope)]
        if weights[0] * slope != 0:
            points.append((net * weights[0] - x) / (weights[0] * slope))
        for residue, grid_lo, grid_hi in lattices(held[1], lot, int(nav / prices[1] + TOL)):
            lo = max(seg_lo, grid_lo)
            hi = np.minimum(np.minimum(affordable, seg_hi), grid_hi)
            if not np.any(hi >= lo - TOL):
                continue
            lower = residue + lot * np.ceil((lo - residue - TOL) / lot)
            upper = residue + lot * np.floor((hi - residue + TOL) / lot)
            probes = [np.full_like(upper, lower), upper]
            for point in points:
                l = residue + lot * np.floor((point - residue) / lot)
                probes += [np.clip(l, lower, upper), np.clip(l + lot, lower, upper)]
            for second in probes:
                wealth = net - slope * second
                y = second * prices[1]
                residual = wealth - x - y
                keep = (upper >= lower) & (residual >= -TOL) & (wealth > 0)
                if not keep.any():
                    continue
                residual = np.maximum(residual[keep], 0)
                cost = nav - wealth[keep]
                error = .5 * (np.abs(x[keep] - weights[0] * wealth[keep])
                              + np.abs(y[keep] - weights[1] * wealth[keep]) + residual) / wealth[keep]
                q1, q2 = first[keep], second[keep].astype(int)
                rounded = np.round(error, 12)
                index = np.lexsort((q2, q1, np.round(cost, 8), np.round(residual, 8), rounded))[0]
                item = (rounded[index], round(residual[index], 8), round(cost[index], 8), q1[index], q2[index])
                if best is None or item < best:
                    best = item
    return held.copy() if best is None else np.asarray(best[-2:], dtype=int)


def allocate(held, prices, cash, weights, fees, lot, rounding):
    if lot is None:
        if fees.minimum:
            raise ValueError("Continuous comparator expects proportional commissions only")
        target, _, _, _ = rebalance(held * prices, cash, weights, fees.rate)
        return target / prices
    method = {"down": allocate_down, "min_error": allocate_min_error}[rounding]
    target = method(held, prices, cash, weights, fees, lot)
    if not all(legal_delta(a, b, lot) for a, b in zip(held, target)):
        raise AssertionError("Allocation yielded an illegal order")
    return target
