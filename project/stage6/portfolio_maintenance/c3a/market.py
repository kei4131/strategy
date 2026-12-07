"""Admit only archived raw quotes and separately evidenced corporate actions."""
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path

import pandas as pd

from stage5.portfolio_base.inputs import bond_actions, equity_splits
from src.market_data import load_dated_csv, REPAIR_NAME
from ..run_a import ROOT, digest
from ..state import Q

BASE = "project/results_stage5/portfolio_base/"
DATA = "project/results_stage5/portfolio_data/"
CONTRACT = "project/results_stage5/portfolio_contract/"
FREEZE = "project/results_stage4/frozen_baseline.json"
SYMBOLS = {"D":"512890","G":"159915","B":"511010"}
LABELS = {"D":"dividend","G":"growth","B":"bond"}


@dataclass(frozen=True)
class Point:
    day: date
    opens: dict
    marks: dict
    common: bool


def q(x):
    return Q(str(x))


def load_market():
    spec = json.loads((ROOT/FREEZE).read_text(encoding="utf8"))
    snap = f"project/runtime/snapshots/{spec['snapshot_id']}/data/"
    equity = {name:snap+f"etf_{code}_raw.csv" for name,code in SYMBOLS.items() if name!="B"}
    files = {**equity,"B":DATA+"market/511010_unadjusted.csv"}
    quote_name = BASE+"calendar_and_marks.csv.gz"
    release_name = BASE+"release_manifest.json"
    release=json.loads((ROOT/release_name).read_text(encoding="utf8"))
    if digest(ROOT/quote_name)!=release["sha256"][quote_name]:
        raise ValueError("5.4.2 raw mark archive hash mismatch")
    raw = {key:load_dated_csv(ROOT/name) for key,name in files.items()}
    repaired = load_dated_csv(ROOT/(snap+REPAIR_NAME))[["open","close"]]
    raw["G"].loc[repaired.index,["open","close"]]=repaired
    frame=pd.read_csv(ROOT/quote_name).query("scenario == 'etf_main'")
    if frame.date.duplicated().any() or not frame.date.is_monotonic_increasing:
        raise ValueError("invalid raw market calendar")
    points=[]
    checks=[]
    for row in frame.itertuples(index=False):
        timestamp=pd.Timestamp(row.date)
        open_prices,marks={},{}
        for name,label in LABELS.items():
            op,cl=getattr(row,label+"_raw_open"),getattr(row,label+"_raw_close")
            mark=getattr(row,label+"_valuation")
            traded=getattr(row,label+"_tradable")
            if pd.isna(mark) or mark<=0:
                raise ValueError("no admitted mark")
            marks[name]=q(mark)
            if traded is True or str(traded)=="True":
                source=raw[name].loc[timestamp]
                if op<=0 or cl<=0 or abs(source.open-op)>1e-9 or abs(source.close-cl)>1e-9:
                    raise ValueError((name,row.date,"raw source diverges"))
                if q(cl)!=q(mark):
                    raise ValueError("traded valuation is not raw close")
                open_prices[name]=q(op)
            elif pd.notna(op) or pd.notna(cl):
                raise ValueError("ineligible quote cannot trade")
            else:
                checks.append(dict(date=row.date,asset=name,reason=getattr(row,label+"_status"),
                                   stale_mark=str(q(mark)),execution=False))
        points.append(Point(timestamp.date(),open_prices,marks,len(open_prices)==3))
    if (len(points),sum(p.common for p in points),str(points[-1].day))!=(1910,1908,"2026-12-04"):
        raise ValueError("unexpected raw calendar coverage")
    splits={(day.date(),a):q(factor) for a in ("D","G")
            for day,factor in equity_splits(SYMBOLS[a]).items()}
    events=[(e,s,n) for e,s,n in bond_actions()["511010"] if
            points[0].day <= e.record_date <= e.pay_date <= points[-1].day]
    inputs=[*files.values(),snap+REPAIR_NAME,quote_name,release_name,FREEZE,
            *(snap+f"etf_{SYMBOLS[k]}_actions.csv" for k in ("D","G")),
            DATA+"market/511010_cash_actions.csv",DATA+"market/511520_cash_actions.csv",
            DATA+"cash_action_checks.csv",CONTRACT+"notice_recheck.csv"]
    return points,splits,events,checks,{p:digest(ROOT/p) for p in inputs}
