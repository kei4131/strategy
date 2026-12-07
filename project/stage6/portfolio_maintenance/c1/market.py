"""Read the published 5.4.3 return endpoints without filling gaps."""
from dataclasses import dataclass
from datetime import date, timedelta
import json
from math import isclose

import numpy as np
import pandas as pd

from ..run_a import ROOT, digest


RISK = "project/results_stage5/portfolio_risk/"
RETURNS = RISK + "asset_returns.csv.gz"
RELEASE = RISK + "release_manifest.json"
BRIDGES = "project/results_stage6/tool_selection/core_verified_bridges.csv"
ASSETS = ("dividend", "growth", "bond")
CUTOFF = date(2026, 12, 4)
SUPPORT = (
    ("H_PROXY", "512890 + 511010", "etf_main", "historical economic ETF proxy"),
    ("H_CASH", "512890 + zero strategic cash", "etf_main", "economic ETF plus synthetic cash control"),
    ("H_GROWTH", "512890 + 159915 + 511010", "etf_main", "conditional expansion on same ETF panel"),
    ("T_PROXY", "H20269 + ChinaBond 3–5y government wealth", "theory_main", "index proxy only"),
    ("UNADMITTED", "512890 + 007364/007365", "", "annual-only validation; daily base unavailable"),
    ("NOT_RUN", "gold, overseas and frozen rotation", "", "outside C1"),
)


@dataclass(frozen=True)
class Point:
    day: date
    session: int
    returns: tuple[float, ...] | None
    executable: bool = True


@dataclass(frozen=True)
class Market:
    label: str
    points: tuple[Point, ...]
    calendar: tuple[date, ...]
    assets: tuple[str, ...] = ASSETS

    def window(self, start, end):
        points = tuple(p for p in self.points if start <= p.day <= end)
        if len(points) < 2:
            raise ValueError("not enough observed marks")
        return Market(self.label, points, tuple(d for d in self.calendar if
                      points[0].day <= d <= points[-1].day), self.assets)


def audited_markets():
    release = json.loads((ROOT/RELEASE).read_text(encoding="utf8"))
    if digest(ROOT/RETURNS) != release["sha256"][RETURNS]:
        raise ValueError("reviewed return snapshot hash failed")
    raw = pd.read_csv(ROOT/RETURNS, parse_dates=["date"])
    checks, bridges, markets = [], [], {}
    confirmed = pd.read_csv(ROOT/BRIDGES).query("asset == 'ETF_512890'").iloc[0]
    for scope in ("etf_main", "theory_main"):
        select = raw.loc[raw.scope.eq(scope)]
        carry = select.loc[select.kind.eq("carry")].set_index("date")
        ends = select.loc[select.kind.eq("endpoint")].set_index("date")
        strict = select.loc[select.kind.eq("strict")].set_index("date")
        for frame in (carry, strict, ends):
            if (frame.index.has_duplicates or not frame.index.is_monotonic_increasing
                    or frame.index.max().date() > CUTOFF):
                raise ValueError("unexpected historical labels")
        if not carry.index.equals(strict.index) or carry[ASSETS[0]].iloc[1:].isna().any():
            raise ValueError("invalid published alignment")
        if carry[list(ASSETS)].iloc[0].notna().any() or ends[list(ASSETS)].iloc[0].notna().any():
            raise ValueError("return appears before first observed opening mark")
        values = carry[list(ASSETS)].iloc[1:].to_numpy()
        if not np.isfinite(values).all() or (values <= -1).any():
            raise ValueError("invalid archived economic increment")
        sessions = carry.index.get_indexer(ends.index)
        if (sessions < 0).any() or sessions[0] != 0 or sessions[-1] != len(carry)-1:
            raise ValueError("missing endpoint alignment")
        if not np.array_equal(np.diff(sessions), ends.interval_sessions.iloc[1:].to_numpy()):
            raise ValueError("invalid source interval lengths")
        levels = np.cumprod(np.vstack([np.ones(3), 1 + values]), axis=0)[sessions]
        reconstructed = levels[1:] / levels[:-1] - 1
        actual = ends[list(ASSETS)].iloc[1:].to_numpy()
        diff = float(np.max(np.abs(actual-reconstructed)))
        if not np.isfinite(actual).all() or (actual <= -1).any() or diff > 1e-12:
            raise ValueError("economic endpoint reconstruction failed")
        points = [Point(ends.index[0].date(), 0, None)]
        for stamp, session, moves in zip(ends.index[1:], sessions[1:], actual, strict=True):
            last = points[-1]
            points.append(Point(stamp.date(), int(session), tuple(moves)))
            if session > last.session+1:
                bridges.append(dict(layer=scope, start=last.day, end=stamp.date(),
                                    sessions=session-last.session, **dict(zip(ASSETS,moves,strict=True)),
                                    missing_labels="|".join(d.strftime("%Y-%m-%d")
                                      for d in carry.index[last.session+1:session]),
                                    drift_and_valuation_only=True, interior_execution=False,
                                    explicit_split_check=(scope == "etf_main" and str(stamp.date()) == confirmed.end)))
                if bridges[-1]["explicit_split_check"] and not isclose(
                        moves[0], confirmed.independent_economic_return, rel_tol=0, abs_tol=1e-12):
                    raise ValueError("independent split bridge differs")
        checks.append(dict(layer=scope, start=points[0].day, end=points[-1].day,
                           scheduled_sessions=len(carry), endpoints=len(ends), bridge_count=len(carry)-len(ends),
                           matched_return_intervals=len(ends)-1,
                           archive_missing_interior_labels=len(carry)-len(ends),
                           reconstructed_max_abs=diff, source=RETURNS, sha256=digest(ROOT/RETURNS)))
        markets[scope] = Market(scope, tuple(points), tuple(x.date() for x in carry.index))
    if (len(markets["etf_main"].points), len(markets["theory_main"].points), len(bridges)) != (1908,2757,2):
        raise ValueError("unexpected published cohort")
    return markets, checks, bridges


def synthetic(label, returns, *, blocked=(), assets=ASSETS):
    initial = date(2000,1,1)
    days = tuple(initial+timedelta(days=i) for i in range(len(returns)+1))
    points = tuple(Point(day, i, None if i == 0 else returns[i-1], i not in blocked)
                   for i,day in enumerate(days))
    return Market(label, points, days, assets)
