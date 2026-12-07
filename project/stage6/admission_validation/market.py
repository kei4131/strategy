"""Historical diagnostics from frozen ledgers and limited public NAV evidence."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D
import gzip
import json
import math
import statistics as st

from nav import ROOT, return_level, read_csv
from policy import Clock, MILESTONES, below_stage

BASE=ROOT/"project/results_stage5/portfolio_base"
RISK=ROOT/"project/results_stage5/portfolio_risk"
A=ROOT/"project/results_stage6/product_verification"
RESULT=ROOT/"project/results_stage6/admission_validation"
ETF=BASE/"etf_daily.csv.gz"
MODULE=BASE/"module_ledger.csv.gz"
CLOSE=RISK/"asset_returns.csv.gz"
NEW=RESULT/"inputs/product_facts.json.gz"
WINDOW_START="2023-01-01"
WINDOW_END="2026-12-04"
ANNUAL_HUAXIA="https://www.chinaamc.com/upload/resources/file/2026/03/31/668e7f8e831a46dfb1a9919b7da2eb86.pdf"
OTHER_ANCHORS={
    "007165":[("2022-12-30","2023-12-29",.0299,ANNUAL_HUAXIA),
              ("2023-12-29","2024-12-31",.0414,ANNUAL_HUAXIA),
              ("2024-12-31","2025-12-31",.0046,ANNUAL_HUAXIA)],
    "007166":[("2022-12-30","2023-12-29",.0362,ANNUAL_HUAXIA),
              ("2023-12-29","2024-12-31",.0408,ANNUAL_HUAXIA),
              ("2024-12-31","2025-12-31",.0039,ANNUAL_HUAXIA)],
    "007466":[("2025-12-31","2026-06-30",-.0848,"https://www.hongdianfund.com/FundAnnouncement/Detail/007467/0000000000001r8er6")],
    "007467":[("2025-12-31","2026-06-30",-.0860,"https://www.hongdianfund.com/FundAnnouncement/Detail/007467/0000000000001r8er6")],
}
PAIRS=(
    ("512890","007466","same_index_link_A","90% target ETF minimum; ETF raw mark vs fund NAV"),
    ("512890","007467","same_index_link_C","90% target ETF minimum; fund execution and fees differ"),
    ("159915","110026","same_index_link_A","90% target ETF minimum, fund NAV and cash buffer"),
    ("159915","004744","same_index_link_C","90% target ETF minimum; separate class inception and service charge"),
    ("007364","007165","same_benchmark_different_contract","CHINA permits government bonds and treasury futures; competitive credit and duration unknown"),
    ("007365","007166","same_benchmark_different_contract","same index; cash and derivatives differ, no matched verified actual duration"),
    ("511010","001512","non_equivalent_mid_bond","SSE five-year vs ChinaBond 3–5yr; latter can hold policy bank debt and futures"),
)


def factors(levels):
    seq=list(levels)
    return [b/a-1 for a,b in zip(seq,seq[1:])]


def mdd(levels):
    peak=0.
    drawdown=0.
    for v in levels:
        peak=max(peak,v)
        drawdown=min(drawdown,v/peak-1)
    return drawdown


def series_511():
    """Retain the mark/carry path and strict available common close timestamps."""
    levels={code:{} for code in ("159915","512890","511010")}
    clean={code:set() for code in levels}
    names=dict(zip(levels,("growth","dividend","bond"),strict=True))
    values={code:1. for code in levels}
    rows=read_csv_gz(CLOSE)
    for r in rows:
        if r["scope"]!="etf_main":
            continue
        if r["kind"]=="strict":
            for code,n in names.items():
                if r[n] and math.isfinite(float(r[n])):
                    clean[code].add(r["date"])
        if r["kind"]=="carry":
            for code,n in names.items():
                if r[n] and math.isfinite(float(r[n])):
                    values[code]*=1+float(r[n])
                    levels[code][r["date"]]=values[code]
    return levels,clean


def read_csv_gz(path):
    import csv
    with gzip.open(path,"rt",encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def product_nav():
    raw=json.loads(gzip.decompress(NEW.read_bytes()))
    levels, clean=series_511()
    conditions={c:"frozen ETF total return from marks; fund NAV and exchange clocks differ"
                for c in levels}
    for r in read_csv(A/"nav_daily.csv"):
        c,d=r["code"],r["date"]
        levels.setdefault(c,{})[d]=float(r["reinvested_index"])
        clean.setdefault(c,set()).add(d)
        conditions[c]="A audited cash-adjusted NAV; two publication channels with one valuation chain"
    checks=[]
    discrepancies=[]
    for code,x in raw.items():
        if "unavailable" in x:
            conditions[code]="unavailable: "+x["unavailable"]
            continue
        third={d:tuple(D(z) for z in vals) for d,vals in x["third_party_NAV"].items()}
        if "manager_points" in x:
            issuer=x["manager_points"]
            shared=set(issuer)&set(third)
            mismatch_days=set()
            serial_differences=0
            for d in sorted(shared):
                official=tuple(D(y) for y in issuer[d][:2])
                received=third[d]
                if official==received:
                    continue
                displayed=all(a.quantize(D(".0001"))==b.quantize(D(".0001")) for a,b in zip(official,received,strict=True))
                if displayed:
                    serial_differences+=1
                else:
                    mismatch_days.add(d)
                discrepancies.append(dict(code=code,date=d,official_unit=official[0],distributor_unit=received[0],
                                          official_cumulative=official[1],distributor_cumulative=received[1],
                                          at_display_precision="match" if displayed else "mismatch"))
            mismatched=len(mismatch_days)
            levels[code]={d:float(1+D(v[2])) for d,v in issuer.items()}
            clean[code]=shared-mismatch_days
            conditions[code]=("issuer adjusted-return curve plus third-party unit/cumulative NAV"
                              if not mismatched else "issuer published return; third-party point differences retained")
            checks.append(dict(code=code,kind="day_points",start=min(shared),end=max(shared),observations=len(shared),
                               expected=None,observed=None,difference=None,within=mismatched==0,mismatch_count=mismatched,serialized_only_count=serial_differences,
                               source=f"https://www.efunds.com.cn/Mobile/fund/{code}.shtml"))
            anchors=[]
            for year, official in x["manager_annual"].items():
                yr=int(year)
                begins=[d for d in levels[code] if d<f"{yr}-01-01"]
                ends=[d for d in levels[code] if d<f"{yr+1}-01-01"]
                if begins and ends:
                    anchors.append((max(begins),max(ends),float(official),f"https://www.efunds.com.cn/Mobile/fund/{code}.shtml"))
        else:
            data=return_level(third,{d:D(v[0]) for d,v in x["distributor_actions"].items()})
            levels[code]={d:float(value) for d,value in data.items()}
            clean[code]=set(data)
            conditions[code]="public third-party cash reconstruction, issuer endpoint corroboration, no daily independent audit"
            anchors=OTHER_ANCHORS[code]
        results=[]
        for first,last,expected,url in anchors:
            p=levels[code]
            observed=p[last]/p[first]-1 if first in p and last in p else None
            delta=observed-expected if observed is not None else None
            within=delta is not None and abs(delta)<=.00015
            results.append(within)
            checks.append(dict(code=code,kind="published_period",start=first,end=last,observations=None,
                               expected=expected,observed=observed,difference=delta,within=within,mismatch_count=None,serialized_only_count=None,source=url))
        if not results or not all(results):
            conditions[code]="insufficient_or_discrepant_period_anchors: "+conditions[code]
    rows=[]
    immutable_dates=sorted(levels["512890"])
    date_index={d:i for i,d in enumerate(immutable_dates)}
    for primary,alt,category,risk in PAIRS:
        old,new=levels.get(primary,{}),levels.get(alt,{})
        common=sorted(d for d in set(old)&set(new)&set(date_index) if WINDOW_START<=d<=WINDOW_END)
        contiguous=[(p,q) for p,q in zip(common,common[1:]) if date_index[q]==date_index[p]+1
                    and q in clean[primary] and q in clean[alt]]
        left=[old[q]/old[p]-1 for p,q in contiguous]
        right=[new[q]/new[p]-1 for p,q in contiguous]
        can=len(contiguous)>=252 and not conditions[alt].startswith(("unavailable","insufficient"))
        start,end=(common[0],common[-1]) if common else (None,None)
        pct_old=old[end]/old[start]-1 if can else None
        pct_new=new[end]/new[start]-1 if can else None
        rows.append(dict(primary=primary,alternative=alt,relationship=category,start=start,end=end,
                         valid_anchors=len(common),paired_1session=len(contiguous),primary_basis=conditions[primary],
                         alternative_basis=conditions[alt],report_scope="conditional_holding_diagnostic" if can else "qualitative_or_anchor_only",
                         total_primary=pct_old,total_alt=pct_new,holding_gap=pct_new-pct_old if can else None,
                         annual_tracking_dispersion=st.stdev([a-b for a,b in zip(left,right,strict=True)])*math.sqrt(252) if can else None,
                         correlation=st.correlation(left,right) if can else None,
                         ann_vol_primary=st.stdev(left)*math.sqrt(252) if can else None,
                         ann_vol_alt=st.stdev(right)*math.sqrt(252) if can else None,
                         mdd_primary=mdd(v for d,v in old.items() if start<=d<=end) if can else None,
                         mdd_alt=mdd(v for d,v in new.items() if start<=d<=end) if can else None,
                         known_structural_gap=risk,duration_verified=False,live_substitution_ready=False))
    return rows,checks,discrepancies


def archived_paths():
    relevant = [x for x in read_csv_gz(ETF) if x["scenario"]=="etf_main" and x["group"] in {"A","E"}]
    arr={group:{r["date"]:r for r in relevant if r["group"]==group} for group in ("A","E")}
    assert arr["A"].keys()==arr["E"].keys()
    return arr


def risk_overlay(paths):
    rotation={r["date"]:r for r in read_csv_gz(MODULE) if r["scenario"]=="etf_main" and r["group"]=="E" and r["module"]=="rotation"}
    assert set(rotation)==set(paths["E"])
    daily,summaries=[],[]
    for sleeve in (0.,.05,.15):
        share=sleeve*2
        baseline=100000.
        peak=baseline
        total_fee=0.
        navs=[baseline]
        subset=[]
        for day,a in paths["A"].items():
            e=paths["E"][day]
            get=lambda name: (1-share)*float(a[name])+share*float(e[name])
            nav=get("nav")
            g,red,b=get("growth"),get("dividend"),get("bond")
            strategic_actual=share*(float(rotation[day]["growth"])+float(rotation[day]["dividend"]))/nav
            equity=(g+red)/nav
            fee=get("commission")+get("slippage")
            peak=max(peak,nav)
            amount_cash=get("waiting")+get("ordinary")+get("locked")+get("receivable")-get("liabilities")
            if not math.isclose(g+red+b+amount_cash,nav,abs_tol=.01):
                raise ArithmeticError("archived ledger doesn't reconcile")
            point=dict(date=day,dynamic_target=sleeve,base_equity_target=.5,nav=nav,drawdown=nav/peak-1,
                       growth_weight=g/nav,equity_weight=equity,rotation_equity_actual=strategic_actual,
                       excess_vs_sleeve=strategic_actual-sleeve,cash_and_receivables=amount_cash/nav,
                       dormant_rotation=float(rotation[day]["growth"])+float(rotation[day]["dividend"])==0 and sleeve>0,
                       style_concentration=(g/(g+red))**2+(red/(g+red))**2 if g+red else None,
                       total_direct_fee_proxy=fee,rotation_cost=share*(float(rotation[day]["commission"])+float(rotation[day]["slippage"])),
                       over_equity_5pp=equity>.55,under_equity_5pp=equity<.45,scope="A/E linear frozen proxy")
            total_fee+=fee
            navs.append(nav)
            subset.append(point)
        daily.extend(subset)
        n=len(subset)
        summaries.append(dict(dynamic_target=sleeve,start=subset[0]["date"],end=subset[-1]["date"],n=n,
                              total_return=navs[-1]/baseline-1,max_drawdown=min(x["drawdown"] for x in subset),
                              annual_vol=st.stdev(factors(navs))*math.sqrt(252),
                              avg_equity=st.mean(x["equity_weight"] for x in subset),
                              min_equity=min(x["equity_weight"] for x in subset),max_equity=max(x["equity_weight"] for x in subset),
                              max_growth=max(x["growth_weight"] for x in subset),max_dynamic_equity=max(x["rotation_equity_actual"] for x in subset),
                              end_equity=subset[-1]["equity_weight"],
                              avg_style_concentration=st.mean(x["style_concentration"] for x in subset if x["style_concentration"] is not None),
                              dormant_rounds=sum(x["dormant_rotation"] for x in subset),
                              dynamic_exposure_above_slice_days=sum(x["excess_vs_sleeve"]>1e-12 for x in subset),
                              equity_above_55_days=sum(x["over_equity_5pp"] for x in subset),equity_below_45_days=sum(x["under_equity_5pp"] for x in subset),
                              execution_while_over_55_days=sum(x["rotation_cost"]>0 and x["over_equity_5pp"] for x in subset),
                              original_scaled_fee=total_fee,scope="separate frozen A/E sleeves; 511010 proxy; proportional fee; no budget-driven new trades"))
    return daily,summaries


def synthetic(kind):
    initial=date(2025,1,1)
    for i in range(124):
        day=initial+timedelta(days=i)
        amount=.78 if 60<=i<119 else 1.01
        state="closure" if day.weekday()>=5 else "valid"
        urgent=False
        capable=True
        if kind=="chattering":
            amount=(.78,.82,.89,.91,.99,1.01,1.02)[(i//6)%7]
            capable=amount>=.9
        elif kind=="missing_and_withdrawal":
            if i==22:
                state="missing"
                amount=None
            if i in (65,66):
                urgent=i==65
                amount=.67
            capable=not (18<=i<=28)
        elif kind=="unknown_pool_after_authorization":
            capable=not (31<=i<=37)
            if not capable:
                state="unknown"
        if state=="valid" or state in {"missing","unknown"} or urgent:
            yield day,(None if amount is None else round(50000*amount,10)),state,urgent,capable


def sensitivities(paths):
    # Each tuple (upgrade days, downside trigger, downside days) changes one factor.
    grid=[(x,D(".8"),30) for x in (0,15,30,60)]
    grid += [(30,v,30) for v in (D(".7"),D(".9"))]
    grid += [(30,D(".8"),v) for v in (0,15,60)]
    events,summaries=[],[]
    paths_to_compare={}
    for group, rows in paths.items():
        scale=50000/100000
        paths_to_compare["historical_proxy_"+group]=[(date.fromisoformat(k),float(x["nav"])*scale,"valid",False,True)
                                                     for k,x in rows.items()]
    for name in ("boundary","chattering","missing_and_withdrawal","unknown_pool_after_authorization"):
        paths_to_compare[name]=list(synthetic(name))
    for name,obs in paths_to_compare.items():
        historical=name.startswith("historical")
        for up_days,floor,down_days in grid:
            up,down=Clock(),Clock()
            last_state,last_up,last_down=None,False,False
            up_count=down_count=transitions=amount_transitions=urgent_count=unobserved=zero_feasible=0
            observed_below=0
            longest_below=0
            prior_amount=None
            triggered=[]
            first_up=None
            first_before=None
            for day,nav,status,urgent,full in obs:
                amount=nav>=MILESTONES[6] if nav is not None and status=="valid" else None
                full_up=amount and full if amount is not None else None
                below=below_stage(D(str(nav)) if nav is not None else None,7,floor)
                rising,up_elapsed=up.observe(day,full_up,status,up_days)
                falling,down_elapsed=down.observe(day,below,status,down_days)
                if full_up is True and first_before is None:
                    first_before=day
                if amount is not None:
                    amount_transitions+=prior_amount is not None and prior_amount != amount
                    prior_amount=amount
                if full_up is None:
                    unobserved+=1
                if nav is not None and D(str(nav)) * D(".30") < D("14167.3319"):
                    zero_feasible+=1
                stage_status=("immediate_safety_review" if urgent else "unknown" if status!="valid" else
                              "downgrade_review" if falling else "amount_eligible" if rising else
                              "below_watch" if below else "normal_or_wait")
                if urgent:
                    urgent_count+=1
                    triggered.append(str(day))
                if below and status=="valid":
                    observed_below+=1
                    longest_below=max(longest_below,down_elapsed)
                if rising and not last_up:
                    up_count+=1
                    if first_up is None:
                        first_up=day
                if falling and not last_down:
                    down_count+=1
                if stage_status!=last_state:
                    transitions+=last_state is not None
                    events.append(dict(path=name,up_days=up_days,trigger_floor=floor,down_days=down_days,date=day,
                                       nav=nav,observed_state=status,new_state=stage_status,
                                       up_elapsed_calendar=up_elapsed,below_elapsed_calendar=down_elapsed,
                                       authorization_generated=False))
                last_state,last_up,last_down=stage_status,rising,falling
            wait=(first_up-first_before).days if first_up and first_before else None
            summaries.append(dict(path=name,up_days=up_days,trigger_floor=floor,down_days=down_days,
                                  scope="historical amount only H assumed / no actual reserve authorization" if historical else "synthetic full conditions",
                                  observations=len(obs),start=obs[0][0],end=obs[-1][0],amount_transitions=amount_transitions,
                                  review_eligibility_count=up_count,downgrade_review_counts=down_count,visible_state_transitions=transitions,
                                  unknown_observations=unobserved,subthreshold_observations=observed_below,
                                  longest_below_calendar=longest_below,first_possible_day=first_before,first_review_day=first_up,
                                  calendar_wait_days=wait,below_one_lot_proxy_count=zero_feasible,
                                  urgent_immediate=urgent_count,urgent_dates="|".join(triggered),authorization_generated=False))
    return events,summaries
