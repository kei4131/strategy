"""Read-only delivery verifier, independent from accounting and governance code."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path


def expect(wanted, got, path=""):
    if isinstance(wanted,dict):
        if isinstance(got,dict):
            for key,value in wanted.items():
                expect(value,got[key],path+"."+key)
            return
    elif isinstance(wanted,list):
        if isinstance(got,list) and len(wanted)==len(got):
            for idx,(v,w) in enumerate(zip(wanted,got,strict=True)):
                expect(v,w,f"{path}[{idx}]")
            return
    else:
        if wanted==got and (wanted is not False and wanted is not True or type(got) is bool):
            return
        if wanted is not None and got is not None and not isinstance(got,bool) and not isinstance(wanted,bool):
            try:
                if Fraction(wanted)==Fraction(got):
                    return
            except (TypeError,ValueError,ZeroDivisionError):
                pass
    raise ValueError(f"{path} actual {got!r}, expected {wanted!r}")


def check_nav(snapshot):
    if snapshot["N"] is not None:
        net=Fraction(snapshot["I"])-Fraction(snapshot["O"])
        expect(str(net),snapshot["N"],"N")
        if Fraction(snapshot["H"])<net:
            raise ValueError("historical net peak below current")
    if snapshot["U"] is not None:
        u,q,h=map(Fraction,(snapshot["U"],snapshot["Q"],snapshot["high"]))
        expect(str(u*q),snapshot["NAV"],"V")
        if h< u or h<=0:
            raise ValueError("invalid high")
        expect(str(1-u/h),snapshot["DD"],"DD")
    for interval in snapshot["completed"]:
        expect(str(1-Fraction(interval["last_U"])/Fraction(interval["high"])),interval["DD"],"terminal DD")


def verify(case_path,output_path,legacy_path=None):
    raw=case_path.read_bytes()
    registry=json.loads(raw)
    output=json.loads(output_path.read_bytes())
    digest=hashlib.sha256(raw).hexdigest()
    expect(registry["protocol"],output["protocol"],"protocol")
    expect(digest,output["preregistered_sha256"],"input digest")
    expect([r["id"] for r in registry["cases"]],[r["id"] for r in output["results"]],"case IDs")
    if len({r["id"] for r in output["results"]})!=len(output["results"]):
        raise ValueError("duplicate result ID")
    counts=Counter()
    for case,row in zip(registry["cases"],output["results"],strict=True):
        actual=row["actual"]
        expect(case["expected"],actual,case["id"])
        kind=case["engine"]
        if kind=="nav":
            check_nav(actual)
        elif kind=="rebuild":
            check_nav(actual["before"])
            check_nav(actual["after"])
        elif kind=="operation":
            recorded=actual["ledger"]["raw_records"]
            expect(actual["ledger"]["recorded"],[r["id"] for r in recorded],"immutable receipt record")
            if actual["ledger"]["free"] is not None and actual["audit"]["funds"] is not None:
                expect(actual["ledger"]["free"],actual["audit"]["funds"]["free"],"audited free cash")
                expect(actual["ledger"]["restricted"],actual["audit"]["funds"]["restricted"],"audited restricted cash")
                expect(actual["ledger"]["units"],actual["audit"]["units"],"audited quantity")
        counts[kind]+=1
    if legacy_path is not None:
        legacy=json.loads(legacy_path.read_bytes())
        expect(registry["base"],legacy["implementation"],"legacy source commit")
        expect(digest,legacy["preregistered_sha256"],"legacy input digest")
        expect([r["id"] for r in registry["cases"] if "legacy" in r],
               [r["id"] for r in legacy["cases"]],"legacy explicitly paired IDs")
    return counts


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases",type=Path)
    parser.add_argument("actual",type=Path)
    parser.add_argument("--legacy",type=Path)
    args=parser.parse_args()
    result=verify(args.cases,args.actual,args.legacy)
    print(f"Registered matches: {sum(result.values())}. Groups: {dict(sorted(result.items()))}")


if __name__=="__main__":
    main()
