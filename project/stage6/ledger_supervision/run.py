"""Replay the locked 6.4.3–6.4.4 synthetic cases."""
import argparse
from datetime import date
from fractions import Fraction
import hashlib
import json
from pathlib import Path

from ..ledger_foundation.budget import budget
from ..ledger_foundation.ledger import cycle, reconcile, nonnegative
from .audit import audit_budget, audit_operation
from .nav import nav, rebuild
from .operations import DEFAULT_RULES, apply_receipts, precheck, record_receipts
from .policy import alerts, cooling, coverage, days, observation


RESULTS = Path(__file__).resolve().parents[2] / "results_stage6" / "ledger_supervision"


def observe(use_fixture=None, observations=None, **fields):
    """Fixture expansion; the policy entry only consumes explicit dated evidence."""
    if use_fixture is not None:
        first = date.fromisoformat(fields.get("restart", {}).get("at", fields["start"]))
        end = date.fromisoformat(fields["end"])
        observations = [
            {"date": day, "observed_on": day, "known_at": day+"T12:00:00Z",
             "basis":use_fixture["basis"],"scope":fields["scope"],"rule":fields["rule"],
             "condition_met":True,"proof":{"id":"synthetic-"+day,"evidence":"confirmed",
                                           "freshness":"current","reconciliation":"clear"}}
            for day in days(first,end) if day not in use_fixture.get("omit", [])
            and ("only" not in use_fixture or day in use_fixture["only"])
        ]
    return observation(observations=observations or [], **fields)


def operation(request, opening, authorizations, raw, rules=DEFAULT_RULES,
              historical_cutoff=None, reported=None):
    check = precheck(request,opening,authorizations,rules)
    current = apply_receipts(opening,record_receipts(raw))
    audit = audit_operation(opening,raw,authorizations,rules,request,reported)
    result = {"precheck":check,"ledger":current,"audit":audit,
              "facts_state":"executed" if current["effective_records"] else "unconfirmed" if current["pending"] else "no_execution",
              "scope":request["need"],"rule":request.get("rule")}
    if historical_cutoff:
        result["historical"] = apply_receipts(opening,record_receipts(raw,historical_cutoff))
        result["historical_audit"] = audit_operation(
            opening,raw,authorizations,rules,request,reported,cutoff=historical_cutoff)
    return result


def household(life, cycle_input, scope, items, income_assignment):
    totals = reconcile(**life)
    obligations = cycle(**cycle_input)
    allocated = nonnegative(income_assignment["allocated"])
    paid = nonnegative(income_assignment["reported"])
    if paid < allocated:
        raise ValueError("impossible income allocation")
    confirmed_items = {key:dict(value) for key,value in items.items()}
    living = confirmed_items.get("life",{})
    # A supplied life target must refer to the confirmed scope of the obligations projection.
    target = obligations["target"]
    explicit = living.get("target")
    same = target is not None and explicit is not None and nonnegative(explicit)==target
    if "life" in confirmed_items and not same:
        living.pop("target_proof",None)
    return {"summary":totals,"cycle":obligations,"coverage":coverage(confirmed_items,scope),
            "unassigned":paid-allocated,"income_assignment_authorizes":False}


def budgets(cash, actions, receipts, reservation_records):
    book = budget(cash,actions)
    confirmation = audit_budget(cash,receipts,reservation_records)
    confirmation["agrees"] = (confirmation["supported"]
                               and confirmation["cash"]==sum(book["cash"].values())
                               and confirmation["reserved"]==sum(book["reserved"].values()))
    return {"book":book,"audit":confirmation}


def dispatch(engine, data):
    methods = {"coverage":coverage,"nav":nav,"rebuild":rebuild,"operation":operation,
               "observe":observe,"cooling":cooling,"alerts":alerts,"budgets":budgets}
    if engine == "household":
        payload = dict(data)
        payload["cycle_input"] = payload.pop("cycle")
        return household(**payload)
    return methods[engine](**data)


def normalized(value):
    if isinstance(value,Fraction):
        return str(value)
    if isinstance(value,(list,tuple)):
        return [normalized(item) for item in value]
    if isinstance(value,dict):
        return {key:normalized(item) for key,item in value.items()}
    return value


def replay(case_path):
    raw=case_path.read_bytes()
    plan=json.loads(raw)
    cases=plan["cases"]
    if len({x["id"] for x in cases})!=len(cases):
        raise ValueError("duplicate registered case")
    return {"protocol":plan["protocol"],"preregistered_sha256":hashlib.sha256(raw).hexdigest(),
            "results":[{"id":row["id"],"actual":normalized(dispatch(row["engine"],row["input"]))}
                       for row in cases]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases",type=Path,default=RESULTS/"preregistered_cases.json")
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    data=replay(args.cases)
    args.output.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8",newline="\n")
    print(f"Wrote {len(data['results'])} locked cases from {data['preregistered_sha256']}")


if __name__=="__main__":
    main()
