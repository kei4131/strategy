"""Versioned normalized input rows with clock and double-count checks."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import re

from .ledger import amount, shanghai, ZERO, ONE

SCHEMA_VERSION="5.4.1-B.v1"
ASSET={
    "asset_id":("string","交易所代码或指数的版本化标识"),
    "asset_type":("enum","etf / index / fund"),
    "date":("date","北京时间自然日期键"),
    "valuation_date":("date","经济估值对应日期，可能早于观察或交易"),
    "available_at":("datetime?","确证被市场取得的时点，未知留空"),
    "definitively_seen_at":("datetime?","明确能够查到的最迟观察时点；单独标记且延后使用"),
    "raw_open":("decimal?","未复权实际观测开盘，非交易状态留空"),
    "raw_close":("decimal?","未复权原始收盘，估值回填另外保存"),
    "valuation_mark":("decimal?","按日历生成的估值，陈旧价与交易价隔离"),
    "adjusted_close":("decimal?","有明确调整约定的复权点位"),
    "total_return_index":("decimal?","理论层指数全收益点位"),
    "daily_total_return":("decimal?","经济收益或全收益变化率；跨度大于一日时留空"),
    "distribution":("decimal?","事件表引用得出的每旧份金额，供诊断"),
    "scheduled_session":("bool","交易所计划会话，不等同于有行情"),
    "tradable":("bool?","有历史成交证据，未知留空"),
    "stale_price":("bool","因已知停牌或休市使用陈旧估值"),
    "status":("enum","observed_trade / known_halt / missing_data / venue_closed / index_or_nav"),
    "price_basis":("enum","index_total / raw_plus_events / adjusted_total / fund_unit_nav"),
    "data_source":("string","来源及处理口径标识"),
    "source_hash":("sha256","原始输入文件的哈希"),
    "null_reasons":("object","每个留空字段的原因字典"),
}
STRATEGY={
    "strategy_id":("string","冻结版本或显式构造标识"),
    "valuation_date":("date","策略收盘净值对应日期"),
    "strategy_nav":("decimal","包括其内部证券、现金及已发生交易费用的净值"),
    "strategy_daily_return":("decimal?","收益率，首日或断档可以为空"),
    "strategy_cash":("decimal?","对账用策略内部现金，已含在策略净值"),
    "strategy_fee":("decimal?","策略内部费用，已含在策略净值"),
    "strategy_available_date":("date?","真正可得时点对应的北京时间日期"),
    "strategy_available_at":("datetime?","策略净值可得时点"),
    "underlying_position_weights":("object?","证券代码到实际净值权重，对账和风险穿透"),
    "null_reasons":("object","每个留空字段的原因字典"),
    "data_source":("string","来源及版本"),
    "source_hash":("sha256","原输入哈希"),
}
EVENT={
    "asset_id":("string","产生公司行动的证券"),
    "event_id":("string","幂等标识"),
    "published_date":("date?","公告日标签，不代表00:00已公布"),
    "announced_at":("datetime?","经证实的公告时点"),
    "record_date":("date","权益登记日"),
    "ex_date":("date","除息或除权日"),
    "pay_date":("date?","现金红利发放日"),
    "available_cash_at":("datetime?","有证据的账户资金可交易时点"),
    "cash_per_old_share":("decimal?","每旧份现金金额"),
    "shares_per_old_share":("decimal","拆分比；现金事件为1"),
    "verification_status":("string","证据级别及状态"),
    "data_source":("string","原始公告或档案标识"),
    "source_hash":("sha256","来源文件的校验指纹"),
    "null_reasons":("object","每个留空字段的原因字典"),
}


def date_label(text):
    if not isinstance(text,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",text):
        raise ValueError("Use an ISO date label")
    return date.fromisoformat(text)


def timestamp(text):
    if not isinstance(text,str):
        raise ValueError("A timestamp must declare its timezone")
    return shanghai(datetime.fromisoformat(text))


def validate(table,row):
    fields={"asset":ASSET,"strategy":STRATEGY,"event":EVENT}[table]
    absent=fields.keys()-row.keys()
    if absent or not isinstance(row.get("null_reasons"),dict):
        raise ValueError(f"Missing fields or null metadata: {sorted(absent)}")
    reasons=row["null_reasons"]
    for name,(label,_) in fields.items():
        value=row[name]
        if label.endswith("?"):
            if value is None:
                if not reasons.get(name):
                    raise ValueError(f"Null requires an explanation: {name}")
                continue
            label=label[:-1]
        if value is None:
            raise ValueError(f"Required field {name}")
        if label=="date":
            date_label(value)
        elif label=="datetime":
            timestamp(value)
        elif label=="bool" and type(value) is not bool:
            raise ValueError(f"{name} requires a boolean")
        elif label=="decimal":
            number=Decimal(str(value))
            if not number.is_finite() or ("return" not in name and number<ZERO):
                raise ValueError(f"Invalid number in {name}")
        elif label=="sha256" and not re.fullmatch(r"[0-9a-f]{64}",value):
            raise ValueError("Invalid source hash")
        elif label=="string" and (not isinstance(value,str) or not value.strip()):
            raise ValueError(f"{name} requires a nonempty string")
        elif label=="object" and not isinstance(value,dict):
            raise ValueError(f"{name} requires an object")
    if table=="asset":
        _asset_row(row)
    elif table=="strategy":
        _strategy_row(row)
    else:
        _event_row(row)
    return row


def _asset_row(row):
    if row["asset_type"] not in {"etf","index","fund"}:
        raise ValueError("Invalid asset type")
    if row["status"] not in {"observed_trade","known_halt","missing_data","venue_closed","index_or_nav"}:
        raise ValueError("Invalid market status")
    if row["price_basis"] not in {"index_total","raw_plus_events","adjusted_total","fund_unit_nav"}:
        raise ValueError("Invalid price basis")
    if row["tradable"] is True and (row["status"]!="observed_trade" or not row["scheduled_session"] or
                                     row["raw_open"] is None or amount(row["raw_open"])<=ZERO or row["stale_price"]):
        raise ValueError("Only an observed open on a scheduled session is tradable")
    if row["status"]!="observed_trade" and row["raw_open"] is not None:
        raise ValueError("A stale, nontrading or theoretical observation cannot contain a raw open")
    if row["status"]=="missing_data" and row["valuation_mark"] is not None:
        raise ValueError("Unexplained missing data cannot create a valuation")
    if row["stale_price"] and (row["valuation_mark"] is None or row["status"] not in {"known_halt","venue_closed"}):
        raise ValueError("A stale mark requires a confirmed halt or market closure")
    valuation=date_label(row["valuation_date"])
    if date_label(row["date"])<valuation:
        raise ValueError("Date label cannot predate the valuation")
    available,seen=(timestamp(row[x]) if row[x] is not None else None for x in ("available_at","definitively_seen_at"))
    if available and available.date()<valuation or seen and (seen.date()<valuation or available and seen<available):
        raise ValueError("Availability observations precede dated information")


def _strategy_row(row):
    if bool(row["strategy_available_at"])!=bool(row["strategy_available_date"]):
        raise ValueError("The strategy date and its availability instant are both known or both unknown")
    if row["strategy_available_at"] is not None:
        at=timestamp(row["strategy_available_at"])
        if at.date()!=date_label(row["strategy_available_date"]) or at.date()<date_label(row["valuation_date"]):
            raise ValueError("Strategy availability does not match its timestamp")
    nav=amount(row["strategy_nav"])
    if nav<=ZERO or row["strategy_cash"] is not None and amount(row["strategy_cash"])>nav:
        raise ValueError("Invalid strategy cash or NAV")
    pos=row["underlying_position_weights"]
    if pos is not None and sum(map(amount,pos.values()),ZERO)>ONE+Decimal("0.000001"):
        raise ValueError("Underlying weights exceed available clean strategy NAV")


def _event_row(row):
    record,ex=map(date_label,(row["record_date"],row["ex_date"]))
    pay=date_label(row["pay_date"]) if row["pay_date"] else None
    if record>ex or pay and pay<ex or amount(row["shares_per_old_share"])<=ZERO:
        raise ValueError("Invalid company-action terms")
    if row["published_date"] and date_label(row["published_date"])>record:
        raise ValueError("The action was not declared by the record date")
    if row["announced_at"]:
        announced=timestamp(row["announced_at"])
        if not row["published_date"] or announced.date()!=date_label(row["published_date"]):
            raise ValueError("Timestamp mismatches notice date")
    if row["available_cash_at"] and (pay is None or timestamp(row["available_cash_at"]).date()<pay):
        raise ValueError("Usable cash cannot predate payment")


@dataclass(frozen=True)
class EngineInput:
    layer: str
    valuation_column: str
    consumes_corporate_actions: bool
    add_internal_fee: bool
    add_fund_operating_fee: bool


def engine_input(layer,basis,*,add_cash_distribution=False,subtract_internal_fee=False,subtract_fund_fee=False):
    legal = {("index","index_total"):"total_return_index",("etf_module","adjusted_total"):"adjusted_close",
             ("etf_module","raw_plus_events"):"raw_close",("etf_module","frozen_strategy"):"strategy_nav",
             ("share_ledger","raw_plus_events"):"raw_close"}
    if (layer,basis) not in legal:
        raise ValueError("The input basis is incompatible with the requested layer")
    if add_cash_distribution and basis!="raw_plus_events":
        raise ValueError("Distribution already embedded in selected economic input")
    if subtract_internal_fee and basis=="frozen_strategy":
        raise ValueError("Frozen strategy NAV already contains internal trading fees")
    if subtract_fund_fee:
        raise ValueError("The published product price or valuation already reflects fund costs")
    return EngineInput(layer,legal[(layer,basis)],basis=="raw_plus_events",subtract_internal_fee,False)
