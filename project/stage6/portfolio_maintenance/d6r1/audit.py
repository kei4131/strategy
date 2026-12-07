"""Independent checks over event, grant, valuation and cash evidence."""
from collections import Counter,defaultdict
from fractions import Fraction as Q

PASS="verified"
FAIL="violation"
UNKNOWN="insufficient_evidence"
NA="not_applicable"
ISOLATED="isolated_external_anomaly"


def audit(rows,events,demands,costs,checks,waits,grants,policy):
    result=[]
    fill_total=defaultdict(Counter)
    spends=defaultdict(lambda:defaultdict(dict))
    sold_dates=defaultdict(set)
    by_day={x["date"]:x for x in rows}
    approvals={g.id:g for g in grants}
    fees={(x["session"],x["need"],x["purpose"],x["asset"],Q(x["gross"]),Q(x["cost"])):x
          for x in checks if x["phase"] in ("open","sale_open_preflight") and x["purpose"]!="followup"
          or x["phase"]=="open" and x["purpose"]=="followup"}
    settled={}
    blocked=False
    for event in events:
        kind=event["state"]
        need=event.get("need","")
        day=event["date"]
        if kind=="cash_trade_allowed" and event.get("origin")=="sale":
            settled.setdefault(need,day)
        if kind=="unknown_quarantine":
            blocked=True
        if kind=="submitted":
            result.append(("unknown_retry",FAIL if blocked else PASS,need,day))
        if kind!="filled":
            continue
        a=event["asset"]
        side=event["side"]
        direct=Q(event["fee"])+Q(event["slippage"])
        gross=Q(event["gross"])
        l=fill_total[day]
        l["orders"]+=1
        l["gross_"+side]+=gross
        l["commission"]+=Q(event["fee"])
        l["slip"]+=Q(event["slippage"])
        result.append(("unknown_retry",FAIL if blocked else PASS,need,day))
        result.append(("economic_fill",PASS if Q(event["paid"])==gross+(direct if side=="buy" else -direct)
                       else FAIL,need,day))
        if "session" not in event:
            for key in ("authority","shares","cross_demand","settlement","cash_debit","fee_exception"):
                result.append((key,UNKNOWN,need,day))
            continue
        i=event["session"]
        n=Q(event["shares"])
        position=Q(event["owned"])
        final=Q(event["positions_after"])
        expected=position+(n if side=="buy" else -n)
        result.append(("shares",PASS if 0<n and n%event["lots"]==0 and expected==final>=0
                       else FAIL,need,day))
        authorized=event["eligible_open"] and event["decision_session"]<i and bool(event["grant_id"])
        if side=="sell":
            authorized &= bool(need) and event["permit_purpose"]=="rebalance" and (
                a,"sell") in map(tuple,event["permit_scope"]) and i<=event["permit_expiry"]
            sold_dates[need].add(day)
            l["sale/"+need]+=n*Q(event["price"])
            authorized &= l["sale/"+need]<=Q(event["permit_maximum"])
        else:
            funds=event["reservation_json"]
            draws=event["draws_json"]
            authorized &= bool(funds) and sum(map(Q,draws.values()))==Q(event["paid"])
            for source,paid in draws.items():
                amount,reserved,expiry,scope,_=funds[source]
                authorized &= (a,"buy") in map(tuple,scope) and (expiry is None or i<=expiry)
                record=spends[day][source]
                if not record:
                    record.update(amount=Q(amount),reserved=Q(reserved),after=Q(event["source_after_json"][source]),paid=0)
                record["paid"]+=Q(paid)
            foreign=bool(need) and any(not s.startswith(need+"/") for s in draws)
            result.append(("cross_demand",FAIL if foreign else PASS if need else NA,need,day))
            result.append(("settlement",PASS if need in settled and settled[need]<day else FAIL if need else NA,need,day))
        result.append(("authority",PASS if authorized else FAIL,need,day))
        if policy.hard is None and policy.soft is None:
            result.append(("single_fee",NA,need,day))
            result.append(("fee_exception",NA,need,day))
        else:
            ratio=direct/gross
            result.append(("single_fee",FAIL if policy.hard is not None and ratio>policy.hard else PASS,need,day))
            if policy.soft is not None and ratio>policy.soft and (policy.hard is None or ratio<=policy.hard):
                purpose="sale" if side=="sell" else "followup" if need else "passive"
                detail=fees.get((i,need,purpose,a,gross,direct))
                if detail is None:
                    status=UNKNOWN
                else:
                    g=approvals.get(detail["grant"])
                    status=PASS if (g and g.purpose==purpose and a in g.assets and i<=g.expires
                        and Q(detail["delta"])>=Q(".005") and Q(detail["risk_after"])<Q(detail["risk_before"])
                        and detail["improves"]) else FAIL
                result.append(("fee_exception",status,need,day))
            else:
                result.append(("fee_exception",NA,need,day))
    for day,summary in spends.items():
        for source,rec in summary.items():
            result.append(("cash_debit",PASS if 0<=rec["paid"]<=rec["reserved"]<=rec["amount"]
                and rec["amount"]-rec["paid"]==rec["after"] else FAIL,source,day))
    for row in rows:
        day=row["date"]
        l=fill_total[day]
        agrees=(l["orders"]==row["orders"] and all(abs(float(l[x])-row[y])<1e-7
            for x,y in (("gross_buy","buy"),("gross_sell","sell"),("commission","fees"),("slip","slippage"))))
        result.append(("economic_reconciliation",PASS if agrees else FAIL,"",day))
        result.append(("nonnegative_cash",PASS if row["free"]>=row["eligible"]>=0
                       and row["locked"]>=0 and row["receivable"]>=0 else FAIL,"",day))
    for need,dates in sold_dates.items():
        result.append(("duplicate_sale",PASS if len(dates)==1 else FAIL,need,min(dates)))
    for record in costs:
        need=record["id"]
        direct=Q(record["actual_direct"])
        realized=Q(record["actual_gross"])
        anchor=Q(record["estimated_gross"])
        executions=[e for e in events if e["state"]=="filled" and e["need"]==need]
        aligned=sum((Q(e["fee"])+Q(e["slippage"]) for e in executions),Q(0))==direct and (
            sum((Q(e["gross"]) for e in executions),Q(0))==realized)
        finished=any(e["side"]=="buy" for e in executions)
        within=direct<=policy.complete_cost*(min(realized,anchor) if finished else anchor)
        result.append(("cumulative_fee",PASS if aligned and within else FAIL,need,record["end"]))
    for d in demands:
        day=d["end"]
        if d["state"]=="completed":
            mark=by_day.get(day)
            if mark is None or "risk_sleeve" not in mark:
                state=UNKNOWN
            else:
                # Closing holdings include any deposit after the fill; the pre-flow restoration
                # border uses economic value immediately after actual activity and before deposit.
                total=Q(str(mark["value"]))-Q(str(mark["flow_in"]))
                threshold=float(policy.ordinary)
                signed=mark.get("preflow_equity")
                sleeve=mark.get("preflow_sleeve")
                internal=mark.get("preflow_internal")
                state=UNKNOWN if signed is None else PASS if total>0 and mark["buys"]>0 and (
                    max(abs(signed),sleeve,internal)<=threshold+1e-11) else FAIL
            result.append(("restoration",state,d["id"],day))
    for row in waits:
        if row["start"] is None:
            continue
        must_exit=row["cancelled"] or row["session"]>=row["deadline"] or (
            row["fresh"] and row["severity"] in ("normal","severe"))
        result.append(("wait_exit",PASS if not must_exit or row["exit"] else FAIL,"",row["date"]))
    return result


def summarize(results):
    return Counter((check,status) for check,status,_,_ in results)
