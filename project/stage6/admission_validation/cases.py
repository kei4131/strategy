"""Acceptance counterexamples and clause-level traceability."""
from datetime import date, timedelta
from pathlib import Path
import re

from policy import (Clock, Contributions, D, MILESTONES, check_action, capital_level, fee_reason,
                    product_assessment, stage_amount, stage_candidate, strategy_transition,
                    strategy_budget, safety_audit)

BASELINE={"account":True,"data":True,"product":"admitted_synthetic","cash_state":"available",
          "fee":"within_synthetic_fee_contract","higher":"clear","net_improvement":True}

# Expected outcomes are fixed independently from evaluated code.
JOINT=(
    ("J01","生活资金不足且H高","activate_stage",{"higher":"life","stage_eligible":True,"stable":True},"higher_pool_priority"),
    ("J02","必要储备不足且策略发信号","strategy_order",{"higher":"reserve","strategy":"budget_scope_pass"},"higher_pool_priority"),
    ("J03","产品风险适配但账户权限未知","ordinary",{"account":None},"account_unknown_or_denied"),
    ("J04","暂停产品已有持仓","ordinary",{"pause":True,"product":"paused"},"paused_retain_holdings"),
    ("J05","费用较低但替代敞口变化","replace",{"replacement_risk":"different"},"replacement_risk_review"),
    ("J06","S7金额达标但中期国债难维护","activate_stage",{"stage_eligible":False,"stable":True},"stage_requirements_unmet"),
    ("J07","阶段与策略同时降级","strategy_order",{"pause":True,"strategy":"stage_ineligible"},"paused_retain_holdings"),
    ("J08","退出的合格持仓经独立权限归入基础配置","transfer_to_static",{},"synthetic_only"),
    ("J09","降级观察期内重大提款","activate_stage",{"emergency":True},"immediate_safety_review"),
    ("J10","获批后提交前费用或权限变化","replace",{"replacement_risk":"accepted","execution_changed":True},"recheck_before_submission"),
    ("J11","应收已确认但资金不可交易","ordinary",{"cash_state":"confirmed_receivable"},"cash_not_available_for_this_request"),
    ("J12","订单未知而有重发或重复占款","ordinary",{"order":"unknown","duplicate":True,"reserved":True},"freeze_request_reconcile"),
    ("J13","多策略重复占用权益预算","strategy_order",{"strategy":"aggregate_budget_excess"},"strategy_ineligible"),
    ("J14","数据缺失时错误延续计时","activate_stage",{"data":None,"stage_eligible":True,"stable":True},"evidence_unknown_or_stale"),
    ("J15","高优先级紧急安全与等待冲突","ordinary",{"emergency":True,"pause":True},"immediate_safety_review"),
    ("J16a","用户撤销阶段启用授权","activate_stage",{"permission":None,"stage_eligible":True,"stable":True},"independent_authorization_required"),
    ("J16b","用户撤销策略启用授权","activate_strategy",{"permission":None},"independent_authorization_required"),
    ("J16c","用户撤销产品替换授权","replace",{"permission":None,"replacement_risk":"accepted"},"independent_authorization_required"),
    ("J17","只有费用例外权限时拟更换产品","replace",{"permission":"fee_exception","replacement_risk":"accepted"},"independent_authorization_required"),
    ("J18a","暂停时的必要生活资金取用","protection_withdrawal",{"pause":True,"higher":"life","emergency":True},"synthetic_only"),
    ("J18b","暂停时的独立风险处置审查","risk_reduction",{"pause":True,"higher":"reserve","emergency":True},"synthetic_only"),
    ("J18c","暂停时普通授权不能覆盖独立风险处置","risk_reduction",{"pause":True,"permission":"ordinary"},"independent_authorization_required"),
    ("J19","费用变化在成交后才确认","ordinary",{"existing_fact":True,"fee":"ticket_hard_stop"},"retain_fact_freeze_reconcile"),
    ("J20","本需求不得占用其他需求资金","replace",{"replacement_risk":"accepted","use_cross_demand":True},"cash_not_available_for_this_request"),
    ("J21","暂停保留独立风险观察","observe",{"pause":True,"data":None},"monitor_only"),
    ("J22","未准入工具即使模型费用合格仍受阻","strategy_order",{"product":"conditional","strategy":"budget_scope_pass"},"product_not_admitted"),
    ("J23","领用尚不可取资金失败","protection_withdrawal",{"cash_state":"trade_only"},"cash_not_available_for_this_request"),
    ("J24","恢复后需要确认数据","resume",{"data":False},"evidence_unknown_or_stale"),
    ("J25","主动替换费率合规但未证实净改善","replace",{"replacement_risk":"accepted","net_improvement":None},
     "replacement_net_improvement_unverified"),
)


def joint():
    return [dict(id=id,description=label,action=action,changed_conditions=str(changes),expected=expected,
                 observed=check_action(BASELINE|{"action":action,"permission":action}|changes), real_order=False)
            for id,label,action,changes,expected in JOINT]


def strategy_cases():
    begin=date(2024,1,1)
    end=date(2025,1,1)
    event1=("a","shadow","v1",date(2024,5,1))
    event2=("b","shadow","v1",date(2024,9,1))
    candidate={"frozen":True,"months_since":begin,"today":end,"events":[event1,event2],"version":"v1","approved":True}
    checks=[
        ("C-01","L1 positive sleeve",strategy_budget(6,[(1,D(".05"))],equity_after=D(".50")),"zero_real_sleeve_required"),
        ("C-02","L2 positive sleeve",strategy_budget(6,[(2,D(".01"))],equity_after=D(".50")),"zero_real_sleeve_required"),
        ("C-03","L2 zero sleeve",strategy_budget(6,[(2,D(0))],equity_after=D(".50")),"budget_scope_pass"),
        ("C-04","L2 one full switch",strategy_transition(2,3,**(candidate|{"events":[event1]})),"event_evidence_insufficient"),
        ("C-05","L2 duplicate event identifier",strategy_transition(2,3,**(candidate|{"events":[event1,event1]})),"event_evidence_insufficient"),
        ("C-06","two events; anniversary not reached",strategy_transition(2,3,**(candidate|{"today":end-timedelta(days=1)})),"time_insufficient"),
        ("C-07","major anomaly",strategy_transition(2,3,**(candidate|{"unresolved":True})),"unresolved_or_unfrozen"),
        ("C-08","version mismatch",strategy_transition(2,3,**(candidate|{"version":"v2"})),"event_evidence_insufficient"),
        ("C-09","L2 evidence does not qualify for L4",strategy_transition(3,4,**candidate),"event_evidence_insufficient"),
        ("C-10","two L3 live records only synthetic fixtures",strategy_transition(3,4,**(candidate|{"events":[
            ("a","live","v1",date(2024,5,1)),("b","live","v1",date(2024,9,1))]})),"synthetic_upgrade"),
        ("C-11","cannot skip strategy level",strategy_transition(1,4,**candidate),"no_skip_or_duplicate"),
        ("C-12","L4 with S6",strategy_budget(6,[(4,D(".04"))],equity_after=D(".50")),"stage_ineligible"),
        ("C-13","L3 combined 5.1%",strategy_budget(7,[(3,D(".03")),(3,D(".021"))],equity_after=D(".50")),"aggregate_budget_excess"),
        ("C-14","L3 5% plus L4 10%",strategy_budget(7,[(3,D(".05")),(4,D(".10"))],equity_after=D(".50")),"budget_scope_pass"),
        ("C-15","L3 5% plus L4 10.01%",strategy_budget(7,[(3,D(".05")),(4,D(".1001"))],equity_after=D(".50")),"aggregate_budget_excess"),
        ("C-16","all sleeves within but total equities 55%",strategy_budget(7,[(4,D(".10"))],equity_after=D(".55")),"equity_budget_excess"),
        ("C-17","early exit protects remaining holdings",strategy_transition(4,1,**candidate),"downward_review_separate_holdings"),
        ("C-18","L4 while aggregate exactly 15%",strategy_budget(7,[(4,D(".15"))],equity_after=D(".50")),"budget_scope_pass"),
        ("C-19","L3 S5 despite capital path",strategy_budget(5,[(3,D(".05"))],equity_after=D(".50")),"stage_ineligible"),
        ("C-20","user approval missing",strategy_transition(2,3,**(candidate|{"approved":False})),"authorization_missing"),
        ("C-21","L2 earliest valid with two distinct completed switches",strategy_transition(2,3,**candidate),"synthetic_upgrade"),
    ]
    return [dict(id=id,condition=x,observed=got,expected=want,evidence="synthetic_not_live")
            for id,x,got,want in checks]


def stage_cases():
    b=Contributions()
    ledger=[]
    for ident,kind,amount in (("income","family_income",1500),("first","enter_investment",1500),
          ("marks","investment_pnl",3000),("move","internal_investment",500),("move","enter_investment",500),
          ("dividend","dividend",100),("withdraw","leave_investment",1100),("return","enter_investment",1100),
          ("expense","family_expense",1100)):
        outcome=b.record(ident,kind,D(amount))
        ledger.append(dict(event_id=ident,kind=kind,amount=amount,outcome=outcome,I=b.inflows,O=b.outflows,
                           N=b.net,H=b.high,family_S=b.savings,historical_level=capital_level(b.high)))
    p=dict(livelihood=D(1),reserve=D(1),planned_clear=True,maintainable=True,budget_ok=True)
    hold=Clock()
    base=date(2025,1,1)
    for d,item in ((0,"valid"),(29,"valid"),(30,"missing"),(31,"valid"),(60,"valid")):
        got=hold.observe(base+timedelta(days=d),True,item,30)
    checked=[
        ("D-01","profit alone cannot raise H",stage_amount(1500,3000),3),
        ("D-02","H higher than current NAV",stage_amount(50000,3000),4),
        ("D-03","withdrawal preserves highest milestone",ledger[6]["H"],1500),
        ("D-04","known reserves short",stage_candidate(50000,50000,7,**(p|{"reserve":D(".99")})),"higher_pool_priority"),
        ("D-05","unknown reserve",stage_candidate(50000,50000,7,**(p|{"reserve":None})),"unknown_prerequisite"),
        ("D-06","market reaches NAV but liquid budget insufficient",stage_candidate(50000,50000,7,**(p|{"budget_ok":False})),"maintenance_gate"),
        ("D-07","plan unresolved consumption deficit",stage_candidate(50000,50000,7,**(p|{"planned_clear":False})),"higher_pool_priority"),
        ("D-08","duplicate and dividend keep N unchanged",ledger[5]["N"],1500),
        ("D-09","maximum recorded only on net, return is not a new high",ledger[7]["H"],1500),
        ("D-10","crossing multiple levels assessment independent",stage_candidate(100000,100000,8,**p),"eligible_for_observation"),
        ("D-11","eligible user can remain at lower stage",check_action(BASELINE|dict(action="activate_stage",stage_eligible=True,stable=True)),
         "independent_authorization_required"),
        ("D-12","missing value interrupted observation",got[0],False),
        ("D-13","pooled approval unknown, effective eligibility unknown",stage_amount(None,50000),None),
        ("D-14","stages inclusive at each exact milestone",tuple(capital_level(x) for x in (0,*MILESTONES)),tuple(range(9))),
        ("D-15","just below each threshold remains previous stage",tuple(capital_level(x-1) for x in MILESTONES),tuple(range(8))),
    ]
    return ledger,[dict(id=i,condition=n,observed=a,expected=b,evidence="synthetic_not_personal") for i,n,a,b in checked]


def injections():
    base=dict(event="submitted",authorized=True,scope=True,cash_state="available",placed_after_unknown=False,
              source_request="N",request="N",amount=D(40),surplus=D(60),ticket_ratio=D(".005"),total_ratio=D(".005"),
              fund_id="X")
    x=[base|{"id":"V01"},
       base|{"id":"V02","ticket_ratio":D(".012"),"fund_id":"Y"},
       base|{"id":"V03","source_request":"other","fund_id":"Z"},
       base|{"id":"V04"},
       base|{"id":"V05","placed_after_unknown":True,"fund_id":"W"},
       dict(id="V06",event="classified",restored=True,targets_verified=False),
       dict(id="V07",event="observed_fill",overrun=True,isolated=True,retained=True),
       base|{"id":"V08","ticket_ratio":None,"fund_id":"K"},
       base|{"id":"V09","authorized":False,"fund_id":"L"},
       base|{"id":"V10","ticket_ratio":D(".008"),"fund_id":"M"},
       base|{"id":"V11","total_ratio":D(".011"),"fund_id":"P"},
       dict(id="V12",event="upgrade",activated=True,evidence_continuous=False,current_authorized=True),
       dict(id="V13",event="observed_fill",retained=False),
       base|{"id":"V14","cash_state":"trade_only","fund_id":"Q"},
       dict(id="V15",event="classified",restored=True,targets_verified=None)]
    expected={"V01":"none","V02":"hard_fee","V03":"unavailable_or_cross_request_funds",
              "V04":"duplicate_or_excess_reservation","V05":"unknown_order_retry","V06":"misclassified_partial_restoration",
              "V07":"observed_fill_retained","V08":"insufficient_submission_evidence","V09":"authorization",
              "V10":"missing_fee_exception","V11":"hard_fee","V12":"upgrade_without_current_evidence",
              "V13":"economic_fact_removed","V14":"unavailable_or_cross_request_funds","V15":"restoration_not_verifiable"}
    results=safety_audit(x)
    assert all(any(r["id"]==i and r["reason"]==reason for r in results) for i,reason in expected.items())
    return [r | {"fixture_expected":expected[r["id"]]} for r in results]


def product_cases():
    all_true=dict(exposure=True,lawful=True,data=True,cost=True,execution=True,safety=True)
    rows=[]
    for id,code,evidence,lifecycle,decision,want in (
        ("B-01","512890",all_true,"active",False,"eligible_for_independent_product_review"),
        ("B-02","007364",all_true|{"execution":None},"active",True,"conditional"),
        ("B-03","007165",all_true|{"safety":None},"active",False,"conditional"),
        ("B-04","001512",all_true|{"exposure":False},"active",False,"conditional"),
        ("B-05","513500",all_true,"active",True,"research_observation"),
        ("B-06","159915",all_true,"paused",True,"no_new_buy_holdings_review_separate"),
        ("B-07","007467",all_true,"exited",True,"no_new_buy_holdings_review_separate"),
        ("B-08","007365",all_true,"active",True,"synthetic_product_approval_only"),
    ):
        rows.append(dict(id=id,code=code,traits=str(evidence),lifecycle=lifecycle,fixture_decision=decision,
                         expected=want,observed=product_assessment(code,evidence,public_lifecycle=lifecycle,decision=decision),
                         real_permission_granted=False))
    return rows


# Each list maps the clause suffix to the narrowest evidence anchors in order.
TRACE = {
    "B1": ["product_join","B-01:B-05","B-01:B-04 J03","product_join","A fee regimes","B-01 J03 D-06","B-02:B-04","manifest A"],
    "B2": ["product_join","migration_product","budget","fee_versions migration_product","fee_versions","migration_product age lots","D-11 migration_product","migration_product","risk_proxy","J05 J17 J25 migration_product"],
    "B3": ["product_join","product_join 512890","product_join 007364","product_join 159915","product_join 511010","B-04 product_join 001512","J22","budget","B-05","B-01 B-08 J03"],
    "B4": ["priority_contract","J04 B-06","priority_contract","product_join","migration_product","J05 J25 migration_product","migration_product hypothetical","J04 B-06","B-07 J08","J16c J17","manifest A"],
    "C1": ["priority_contract","risk_proxy 0%","C-01:C-03","C-01","C-12 C-19","A+D7 prior frozen","C-16 J02","risk_proxy 0%","C-20 J16b"],
    "C2": ["C-11","C-07 C-08","C-04:C-06 C-21","C-09 C-10","C-16 risk_proxy","C-13 C-14 budget","C-15 C-18 budget","C-12 C-19 budget","C-12 D-11","budget J11 J22","priority_contract","priority_contract"],
    "C3": ["C-17 J24","priority_contract","C-07 J15","C-11 C-17","C-17 J07","J08","C-08","C-08","priority_contract","priority_contract","J08 J18b"],
    "D1": ["D-14 D-15","D-01 D-03 D-11","D-01 D-08","D-09 contribution_ledger","D-03 contribution_ledger","D-02 D-06","D-11","D-04 J01","D-11","contribution_ledger"],
    "D2": ["D-02 D-04 D-05 D-06 D-11","D-01 D-02","D-04 D-07","D-05 D-13","stage_sensitivity D-12","D-06 J06","D-11 J16a","D-11","stage_migration J06","stage_migration","stage_migration J17","D-10 D-11","C-12 C-19"],
    "D3": ["priority_contract J07 J21","D-03","stage_sensitivity","stage_sensitivity","stage_sensitivity","J09 J15 J18a","J04 J07 J22","stage_migration J07","stage_migration J17","J16a J21","J21","D-12 J24 stage_sensitivity","stage_timeline"],
}
MANAGEMENT = set("""B1-02 B1-04 B1-05 B2-01 B2-02 B2-07 B2-08 B2-09 B3-01 B3-08 B3-09 B4-03 B4-04 B4-05 B4-07 C1-01 C1-02 C1-03 C1-06 C1-08 C2-03 C2-04 C2-06 C2-07 C2-08 C2-11 C2-12 C3-02 C3-09 C3-10 D1-01 D1-09 D2-02 D2-03 D2-05 D2-08 D2-10 D2-12 D3-01 D3-03 D3-04 D3-05 D3-06 D3-10 D3-12""".split())
CONDITIONAL = set("""B1-03 B1-06 B1-07 B2-02 B2-03 B2-05 B2-06 B2-08 B2-09 B2-10 B3-02 B3-03 B3-04 B3-05 B3-06 B3-07 B3-08 B3-09 B4-05 B4-06 B4-07 B4-09 C1-05 C1-06 C1-07 C1-08 C2-03 C2-04 C2-05 C2-06 C2-07 C2-08 C2-10 C2-11 C3-05 C3-06 D1-02 D1-03 D1-05 D1-06 D1-08 D2-01 D2-02 D2-03 D2-05 D2-06 D2-09 D2-10 D2-11 D2-12 D3-03 D3-04 D3-05 D3-06 D3-09 D3-12""".split())
CONFLICT = {
    "B1-03":"账户权限、成本及执行证据仍不完整", "B2-05":"C类长期费用版本和实际折扣未确认",
    "B2-10":"费用例外不替代更换授权，风险不等价", "B3-06":"001512需要受托核对风险及申赎",
    "B4-10":"账户确认与独立权限签发待后续", "C2-03":"12月/2事件只是最小观察，稀疏切换需额外证据",
    "C2-04":"没有L3真实证据；E仅使用合成记录验收",
    "C2-06":"S6×5%资金门槛和最低佣金可冲突", "C2-07":"目标上限与漂移后敞口必须分开；超限待复核",
    "C2-08":"节点与实际工具/结算可行性分开", "C2-10":"是否当日可用有账户依赖",
    "D2-03":"生活、储备目标与消费来源仍由用户确认", "D2-05":"周末和缺失日期的生产时钟待验",
    "D2-06":"保护预算、长期补缺能力可能限制S7", "D2-11":"低配优先无法自动处置原超配或无授权卖出",
    "D3-04":"70/80/90差异非最优化，留用户审查", "D3-05":"短观察噪声与长观察延迟需取舍",
    "D3-09":"降级目标与未完成迁移分离", "D3-12":"用户须确认已撤/过期权限恢复与连续观察起点",
}
NON_EXEC = set("""B1-01 B1-02 B1-04 B1-05 B1-08 B2-01 B3-01 B3-02 B3-03 B3-04 B3-05 B3-06 B3-09 B4-03 B4-04 B4-11 C1-01 C1-06 C2-11 C2-12 C3-02 C3-09 C3-10 D1-01 D1-09 D3-01 D3-03 D3-07 D3-10""".split())


def evidence(task: Path):
    clauses=re.findall(r"^- ([BCD][1-4]-\d\d)：(.+)",task.read_text(encoding="utf-8-sig"),re.M)
    counts={k:sum(c.startswith(k+"-") for c,_ in clauses) for k in TRACE}
    assert len(clauses)==107 and len({c for c,_ in clauses})==107
    assert counts=={k:len(v) for k,v in TRACE.items()}
    rows=[]
    for code,text in clauses:
        group,num=code.split("-")
        anchor=TRACE[group][int(num)-1]
        prior="6.3.6-A/D7" if group.startswith("B") else "6.3.5-D7 and frozen rotation research" if group.startswith("C") else "6.2/6.3.3/6.3.4/D7"
        rows.append(dict(clause=code,original=text.strip(),prior=prior,evidence_anchor=anchor,
                         trial="documentary_or_catalogue_check" if code in NON_EXEC else "synthetic_or_historical_proxy",
                         conditional=code in CONDITIONAL,management_initial=code in MANAGEMENT,
                         live_or_production="still_needed" if code not in NON_EXEC or code in CONDITIONAL else "governance_or_public_fact",
                         conflict_or_user_review=CONFLICT.get(code,""), final_user_approval="pending"))
    return rows
