"""Detached research policy. Every output is a synthetic assessment."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal as D

MILESTONES = (500, 1000, 1500, 3000, 7500, 20000, 50000, 100000)
SOFT, HARD = D(".005"), D(".01")
EXCEPTION_IMPROVEMENT = D(".005")
CORE = ("512890","007466","007467","007364","007365","159915","110026","004744","511010")
ALTERNATIVE = ("007165","007166","001512")
PRODUCT_FACTS = ("exposure", "lawful", "data", "cost", "execution", "safety")
TRADING = {"ordinary","replace","strategy_order","risk_reduction","protection_withdrawal"}
REQUIRES_ACCOUNT = TRADING | {"activate_stage","activate_strategy","transfer_to_static","resume"}
ORDINARY = {"ordinary","replace","strategy_order","activate_stage","activate_strategy","transfer_to_static","resume"}


def capital_level(value):
    return None if value is None else sum(value >= x for x in MILESTONES)


def stage_amount(h, nav):
    return None if h is None or nav is None else min(capital_level(h), capital_level(nav))


@dataclass
class Contributions:
    inflows: D = D(0)
    outflows: D = D(0)
    high: D = D(0)
    savings: D = D(0)
    unknown: bool = False
    seen: set = field(default_factory=set)

    @property
    def net(self):
        return self.inflows - self.outflows

    def record(self, event_id, kind, amount, confirmed=True):
        if not event_id or amount < 0 or kind not in {
            "enter_investment","leave_investment","family_income","family_expense",
            "internal_investment","investment_pnl","dividend"
        }:
            raise ValueError("invalid funding event")
        if event_id in self.seen:
            return "duplicate_rejected"
        if confirmed is not True:
            self.unknown = True
            return "source_unknown_pending"
        self.seen.add(event_id)
        if kind == "enter_investment":
            self.inflows += amount
        if kind == "leave_investment":
            self.outflows += amount
        if kind == "family_income":
            self.savings += amount
        if kind == "family_expense":
            self.savings -= amount
        self.high = max(self.high, self.net)
        return "recorded"


@dataclass
class Clock:
    first: date | None = None
    last: date | None = None

    def observe(self, when, meets, observation="valid", days=30):
        if self.last is not None and when <= self.last:
            raise ValueError("observation order")
        self.last = when
        if meets is not True or observation in {"missing","stale","unknown"}:
            self.first = None
            return False, 0
        if observation == "closure":
            return False, (when-self.first).days if self.first else 0
        if observation != "valid" or days < 0:
            raise ValueError("unknown observation type or window")
        if self.first is None:
            self.first = when
        elapsed = (when-self.first).days
        return elapsed >= days, elapsed


def stage_candidate(h, nav, requested, *, livelihood, reserve, planned_clear, maintainable, budget_ok):
    if not 0 <= requested <= 8:
        raise ValueError("invalid stage")
    rank = stage_amount(h,nav)
    if rank is None:
        return "unknown_amount"
    if rank < requested:
        return "amount_gate"
    if any(v is None for v in (livelihood,reserve,planned_clear,maintainable,budget_ok)):
        return "unknown_prerequisite"
    if livelihood < 1 or reserve < 1 or not planned_clear:
        return "higher_pool_priority"
    if not maintainable or not budget_ok:
        return "maintenance_gate"
    return "eligible_for_observation"


def below_stage(nav, stage, threshold=D(".8")):
    if not 1 <= stage <= 8 or not 0 < threshold < 1:
        raise ValueError("invalid stage or threshold")
    return None if nav is None else nav < MILESTONES[stage-1]*threshold


def product_assessment(code, facts, *, public_lifecycle="active", decision=False):
    if public_lifecycle in {"paused","exited"}:
        return "no_new_buy_holdings_review_separate"
    if code not in CORE + ALTERNATIVE:
        return "research_observation"
    if any(facts.get(k) is not True for k in PRODUCT_FACTS):
        return "conditional"
    if not decision:
        return "eligible_for_independent_product_review"
    return "synthetic_product_approval_only"


def anniversary(start):
    try:
        return start.replace(year=start.year+1)
    except ValueError:
        return start.replace(year=start.year+1,day=28)


def strategy_transition(current, target, *, frozen, months_since, today, events, version, approved, unresolved=False):
    if target < current:
        return "downward_review_separate_holdings" if approved else "authorization_missing"
    if target != current+1 or target > 4:
        return "no_skip_or_duplicate"
    if unresolved or not frozen:
        return "unresolved_or_unfrozen"
    if current >= 2:
        if months_since is None or today < anniversary(months_since):
            return "time_insufficient"
        independent = {event_id for event_id, kind, ver, end in events
                       if event_id and kind==("shadow" if current==2 else "live")
                       and ver==version and months_since <= end <= today}
        if len(independent)<2:
            return "event_evidence_insufficient"
    return "synthetic_upgrade" if approved else "authorization_missing"


def strategy_budget(stage, levels, *, base_equity=D(".50"), equity_after=None):
    """levels lists current requested strategy sleeves, each with level and total-pool weight."""
    if not 0<=stage<=8 or any(level not in range(5) or w < 0 for level,w in levels):
        raise ValueError("invalid stage, level or weight")
    if any(w > 0 and level < 3 for level,w in levels):
        return "zero_real_sleeve_required"
    if any(w > 0 and ((level==3 and stage<6) or (level==4 and stage<7)) for level,w in levels):
        return "stage_ineligible"
    if sum(w for l,w in levels if l==3)>D(".05") or sum(w for _,w in levels)>D(".15"):
        return "aggregate_budget_excess"
    if equity_after is None:
        return "missing_equity_budget"
    if equity_after>base_equity or sum(w for _,w in levels)>equity_after:
        return "equity_budget_excess"
    return "budget_scope_pass"


def fee_reason(ticket, notional, accrued, initial, revised, *, exception=False, improve=D(0), risk_ok=False):
    if any(v is None for v in (ticket,notional,accrued,initial,revised)):
        return "fee_unknown"
    if min(notional,initial,revised)<=0 or min(ticket,accrued)<0:
        return "fee_invalid"
    if ticket/notional>HARD:
        return "ticket_hard_stop"
    if accrued/min(initial,revised)>HARD:
        return "aggregate_hard_stop"
    if ticket/notional>SOFT and not (exception is True and improve>=EXCEPTION_IMPROVEMENT and risk_ok is True):
        return "ticket_exception_required"
    return "within_synthetic_fee_contract"


def check_action(x):
    action=x["action"]
    if action not in TRADING | REQUIRES_ACCOUNT | {"observe"}:
        raise ValueError("unknown action")
    if x.get("existing_fact"):
        return "retain_fact_freeze_reconcile"
    if action=="observe":
        return "monitor_only"
    if x.get("emergency") and action not in {"protection_withdrawal","risk_reduction"}:
        return "immediate_safety_review"
    if x.get("order")=="unknown" or x.get("duplicate") or x.get("reserved",False):
        return "freeze_request_reconcile"
    if action in ORDINARY and x.get("higher")!="clear":
        return "higher_pool_priority"
    if action in ORDINARY and x.get("pause"):
        return "paused_retain_holdings"
    if action in REQUIRES_ACCOUNT and x.get("account") is not True:
        return "account_unknown_or_denied"
    if x.get("data") is not True:
        return "evidence_unknown_or_stale"
    if action in REQUIRES_ACCOUNT and x.get("permission") != action:
        return "independent_authorization_required"
    if action in {"ordinary","replace","strategy_order","transfer_to_static"} and x.get("product")!="admitted_synthetic":
        return "product_not_admitted"
    if action=="replace":
        if x.get("replacement_risk")!="accepted":
            return "replacement_risk_review"
        if x.get("net_improvement") is not True:
            return "replacement_net_improvement_unverified"
    if action=="activate_strategy" and (x.get("level_qualified") is not True or x.get("product")!="admitted_synthetic"):
        return "strategy_ineligible"
    if action in {"strategy_order","activate_strategy"} and x.get("strategy")!="budget_scope_pass":
        return "strategy_ineligible"
    if action=="activate_stage" and not (x.get("stage_eligible") is True and x.get("stable") is True):
        return "stage_requirements_unmet"
    if action=="resume" and (x.get("stage_eligible") is not True or (x.get("from_downgrade") and x.get("stable") is not True)):
        return "stage_requirements_unmet"
    if action in TRADING:
        if x.get("use_cross_demand") or x.get("cash_state")!="available":
            return "cash_not_available_for_this_request"
        if x.get("execution_changed"):
            return "recheck_before_submission"
        if x.get("fee")!="within_synthetic_fee_contract":
            return "fee_contract_block"
    return "synthetic_only"


def safety_audit(records):
    """Independent event-ledger invariants. Missing event facts are explicit."""
    findings=[]
    claimed={}
    for row in records:
        event=row["event"]
        if not row.get("id") or event not in {"observed_fill","submitted","release","classified","upgrade"}:
            raise ValueError("unsupported audit record")
        verbs=[]
        if event=="observed_fill":
            if row.get("overrun") is True and row.get("isolated") is True and row.get("retained") is True:
                verbs.append(("external_anomaly_isolated","observed_fill_retained"))
            elif row.get("retained") is False:
                verbs.append(("violation","economic_fact_removed"))
            elif row.get("retained") is None:
                verbs.append(("unknown","missing_economic_fact"))
            elif row.get("overrun") is True:
                verbs.append(("violation","overrun_not_isolated"))
        if event=="submitted":
            keys=("authorized","scope","cash_state","placed_after_unknown","source_request","request","amount","surplus","ticket_ratio","total_ratio")
            if any(row.get(k) is None for k in keys):
                verbs.append(("unknown","insufficient_submission_evidence"))
            else:
                if not row["authorized"] or not row["scope"]:
                    verbs.append(("violation","authorization"))
                if row["cash_state"]!="available" or row["source_request"]!=row["request"]:
                    verbs.append(("violation","unavailable_or_cross_request_funds"))
                if row["placed_after_unknown"]:
                    verbs.append(("violation","unknown_order_retry"))
                if row["ticket_ratio"]>HARD or row["total_ratio"]>HARD:
                    verbs.append(("violation","hard_fee"))
                if SOFT<row["ticket_ratio"]<=HARD and row.get("fee_exception") is not True:
                    verbs.append(("violation","missing_fee_exception"))
                source=row.get("fund_id")
                if source is None:
                    verbs.append(("unknown","missing_fund_reservation_identifier"))
                else:
                    claimed[source]=claimed.get(source,D(0))+row["amount"]
                    if row["amount"] < 0 or claimed[source]>row["surplus"]:
                        verbs.append(("violation","duplicate_or_excess_reservation"))
        if event=="release":
            if row.get("fund_id") not in claimed or row.get("released") is None:
                verbs.append(("unknown","release_without_reservation_evidence"))
            elif not 0<=row["released"]<=claimed[row["fund_id"]]:
                verbs.append(("violation","invalid_reservation_release"))
            else:
                claimed[row["fund_id"]]-=row["released"]
        if event=="classified" and row.get("restored"):
            if row.get("targets_verified") is None:
                verbs.append(("unknown","restoration_not_verifiable"))
            elif not row["targets_verified"]:
                verbs.append(("violation","misclassified_partial_restoration"))
        if event=="upgrade" and row.get("activated"):
            if row.get("evidence_continuous") is not True or row.get("current_authorized") is not True:
                verbs.append(("violation","upgrade_without_current_evidence"))
        for status, reason in verbs or [("checked_in_research_scope","none")]:
            findings.append(dict(id=row["id"],event=event,status=status,reason=reason))
    return findings
