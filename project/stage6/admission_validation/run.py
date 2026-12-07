"""6.3.6-E deterministic study runner."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
sys.path.extend((str(ROOT),str(ROOT/"project/stage6/product_verification")))
import budget
import cases
import market
from nav import write_csv, read_csv
from policy import D

PRE="99d4e0cf3ad7a58db6e488dd83db5e2cfaad215f"
A_BASE="85ed39359746ab8596289c5aab8da00fdf7f0db7"
FROZEN=ROOT/"project/results_stage4/frozen_baseline.json"
A_MANIFEST=market.A/"manifest.json"
TASK=ROOT/"06-第六阶段/历史档案/6.3.6-E原始任务与用户确认.md"
PREREG=ROOT/"06-第六阶段/6.3.6-E/预登记.md"
OUT=market.RESULT
REGISTRY=ROOT/"project/stage6/tool_selection/tools.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def protected():
    m=json.loads(FROZEN.read_text(encoding="utf-8"))
    data=ROOT/"project/runtime/snapshots"/m["snapshot_id"]/"data"
    old=[("stage4",data/k,v) for k,v in m["frozen_input_files"].items()]
    old += [("stage4",ROOT/"project"/k,v) for group in ("code_files_sha256","stage4_files_sha256") for k,v in m[group].items()]
    a=json.loads(A_MANIFEST.read_text(encoding="utf-8"))
    old += [("6.3.6-A output",market.A/k,v) for k,v in a["output_sha256"].items()]
    old += [("6.3.6-A input",ROOT/k,v) for k,v in a["inputs"].items()]
    rows=[]
    for group,p,hash in old:
        actual=digest(p)
        rows.append(dict(group=group,path=p.relative_to(ROOT).as_posix(),expected=hash,actual=actual,match=actual==hash))
    assert len(rows)==66
    if not all(r["match"] for r in rows):
        raise ArithmeticError("historical protection mismatch")
    return rows


EX_NOTICES={
    "2021-07-12":("2021-07-10","2021-07-13",D(".010"),D(".011"),"https://notice.10jqka.com.cn/api/pdf/abcc6c0466a2ba12.pdf"),
    "2022-10-13":("2022-10-12","2022-10-14",D(".008"),D(".008"),"https://pdf.dfcfw.com/pdf/H2_AN202210121579084749_1.pdf"),
    "2025-07-10":("2025-07-09","2025-07-11",D(".0083"),D(".0078"),"https://static.cninfo.com.cn/finalpage/2025-07-09/1224105384.PDF"),
}


def early_actions():
    lookup={(r["code"],r["ex_date"]):r for r in read_csv(market.A/"cash_actions.csv")}
    out=[]
    for ex,(published,payment,a,c,source) in EX_NOTICES.items():
        for code,expected in (("007364",a),("007365",c)):
            r=lookup.get((code,ex))
            observed=D(r["cash_per_pre_action_share"]) if r else None
            paid=r["paid_date"] if r else None
            out.append(dict(code=code,ex=ex,published_date=published,actual_time_of_day="unknown",payment=payment,
                            archive_amount=observed,document_per_share=expected,match=observed==expected and payment==paid,
                            additional_to_prior_issuer_table=bool(r and not r["manager_dashboard_record_date"]),source=source))
    return out


CURRENT={
    "512890": (None,50,10,0,None,"identity_and_ongoing","https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-18/512890_20260318_FNWM.pdf"),
    "007466": (120,50,10,0,[[0,150],[7,50],[365,25],[730,0]],"limited_to_standard_file","https://www.hongdianfund.com/FundAnnouncement/Detail/007466/0000000000001t259r"),
    "007467": (0,50,10,25,[[0,150],[7,10],[30,0]],"limited_to_standard_file","https://www.hongdianfund.com/FundAnnouncement/Detail/007467/0000000000001t259s"),
    "159915": (None,15,5,0,None,"identity_and_ongoing","https://www.efunds.com.cn/Mobile/fund/159915.shtml"),
    "110026": (120,15,5,0,[[0,150],[7,50],[30,10],[180,0]],"standard_dynamic_page","https://www.efunds.com.cn/Mobile/fund/110026.shtml"),
    "004744": (0,15,5,25,[[0,150],[7,0]],"standard_dynamic_page","https://www.efunds.com.cn/Mobile/fund/004744.shtml"),
    "007364": (40,15,5,0,[[0,150],[7,0]],"2026-11-30_ordinary_standard","https://www.efunds.com.cn/Mobile/fund/007364.shtml"),
    "007365": (0,15,5,10,[[0,150],[7,0]],"2026-11-30_C_snapshot; post-2026 channel treatment open","https://www.efunds.com.cn/Mobile/fund/007365.shtml"),
    "511010": (None,15,5,0,None,"identity_and_ongoing","https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-19/511010_20260319_W8OE.pdf"),
    "001512": (80,15,5,0,[[0,150],[7,10],[365,5],[730,0]],"alternate_basis_3_to_5_year","https://www.efunds.com.cn/Mobile/fund/001512.shtml"),
}


def contract_audit():
    data={r["code"]:r for r in json.loads(REGISTRY.read_text(encoding="utf-8"))}
    from fees import MID_OTC
    data["001512"]=MID_OTC
    keys=("entry_bp","management_bp","custody_bp","service_bp","redemption_steps")
    out=[]
    for code,confirmed in CURRENT.items():
        assumed=tuple(data[code].get(k) for k in keys)
        actual=tuple(confirmed[:5])
        out.append(dict(code=code,status="matched_snapshot" if assumed==actual else "version_difference",
                        registry_fields=str(assumed),checked_fields=str(actual),field_order="|".join(keys),
                        scope=confirmed[5],source=confirmed[6],verified_account=False,
                        otc_fee_denominator="effective net subscription and pre-fee redemption nominal" if assumed[0] is not None else
                        "undisturbed quote times filled units; actual price and charge records needed",
                        limitation="direct and recurring fees separated; CSRC transition and specific future NAV/refund evidence pending",
                        checked_date="2026-12-07"))
    for code in ("007165","007166"):
        out.append(dict(code=code,status="issuer_prospectus_and_limits_found; exact_channel_version_not_applied",
                        registry_fields=None,checked_fields=None,field_order="|".join(keys),
                        scope="same benchmark different scope; no live order assumptions",source="https://fund.chinaamc.com/product/publishGgList.do?fundcode=007165",
                        verified_account=False,otc_fee_denominator=None,limitation="separate fee and effectiveness audit required",checked_date="2026-12-07"))
    return out


def main(output):
    output.mkdir(parents=True,exist_ok=True)
    histories=market.archived_paths()
    overlay,risk=market.risk_overlay(histories)
    timeline,sensitivity=market.sensitivities(histories)
    product,check,nav_pairs=market.product_nav()
    ledger,stages=cases.stage_cases()
    checks=protected()
    collections={
        "prior_hash_verification":checks,"early_dividends":early_actions(),"fee_contract_versions":contract_audit(),
        "product_alternatives":product,"product_NAV_controls":check,"NAV_point_serialization":nav_pairs,"product_migrations":budget.alternatives(),
        "dynamic_budget":budget.budget_output(),"risk_proxy":risk,"risk_proxy_daily":overlay,
        "permissions":cases.strategy_cases(),"contribution_ledger":ledger,"stage_boundaries":stages,
        "stage_sensitivity":sensitivity,"stage_timeline":timeline,"stage_migration":budget.stage_migrations(),
        "joint_priority":cases.joint(),"audit_injections":cases.injections(),"product_permissions":cases.product_cases(),
        "clause_evidence":cases.evidence(TASK)}
    for key,rows in collections.items():
        if rows and "expected" in rows[0] and "observed" in rows[0] and key in {"permissions","stage_boundaries","joint_priority","product_permissions"}:
            if any(x["expected"]!=x["observed"] for x in rows):
                raise ArithmeticError(f"unexpected policy result: {key}")
        write_csv(output,key+".csv",rows)
    files=[TASK,PREREG,FROZEN,A_MANIFEST,REGISTRY,market.ETF,market.MODULE,market.CLOSE,market.NEW,
           market.A/"nav_daily.csv",market.A/"cash_actions.csv",budget.QUOTES,budget.ROUTE,
           OUT/"inputs/public_source_hashes.csv"]
    inherited=ROOT/"project/stage6/portfolio_maintenance"
    files+= [inherited/p for p in ("state.py","engine.py","b1/contract.py","b1/planner.py","b1/mip.py","c3a/funding.py")]
    files+= [ROOT/"project/stage6/product_verification"/p for p in ("fees.py","nav.py")]
    files+=sorted(Path(__file__).parent.glob("*.py"))
    import platform
    import numpy,scipy
    manifest=dict(preregistration_commit=PRE,inheritance_commit=A_BASE,experiment="6.3.6-E",
                  valuation_cutoff=market.WINDOW_END,research_date_Asia_Shanghai="2026-12-07",
                  python=platform.python_version(),numpy=numpy.__version__,scipy=scipy.__version__,trial_counts={k:len(v) for k,v in collections.items()},
                  inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files},
                  inherited_compatibility="legacy B1 planner R2 with additional D7 checks; no MILP branch invoked",
                  output_sha256={k+".csv":digest(output/(k+".csv")) for k in collections})
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps(manifest["trial_counts"],ensure_ascii=False))
    print("protected: 27 frozen + 19 A outputs + 20 A inputs; no real orders")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=OUT)
    main(p.parse_args().output)
