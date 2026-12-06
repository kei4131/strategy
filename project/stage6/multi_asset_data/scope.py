"""Research admission is a documented decision, separate from the availability of prices."""
from .catalog import ASSETS, TOOLS


def asset_rows():
    for key, (category, exposure, tenor, previous, architecture) in ASSETS.items():
        yield dict(asset_id=key, category=category, exposure=exposure, tenor_or_duration=tenor,
                   previous_tool_library_id=previous, previous_architecture_id=architecture)


def tool_rows(registry):
    for instrument, share, asset in TOOLS:
        yield dict(instrument_id=instrument, prior_product_code=instrument.split("_")[0] if
                   instrument.startswith("511580") else instrument, share_class=share,
                   asset_id=asset, sequence_ids="|".join(s.series for s in registry if s.instrument == instrument)
                   or "not_ingested")


SUPPORT = [
    ("F1", "mixed alternatives","可分别使用可信单资产系列","部分可用，007364优先引用已核验年度",
     "仅冻结ETF账本范围","单资产各层分开，补列沪深300全收益理论基准"),
    ("F2", "both audited theoretical and historical replay","可，三指数全收益","宽基基金仅条件描述",
     "创业板与红利低波可复用；宽基ETF仍为条件数据","主比较使用同层三指数；已冻结ETF单列"),
    ("F3", "audited core and conditional short policy fund","可，国债财富指数配权益全收益",
     "007364为条件，无完整点时证据","原成长/红利/国债可按原冻结时钟复用",
     "进入核心对照，短政金债仅作另列敏感性候选"),
    ("F4", "conditional gold tool","人民币现货价格仅作条件性价格对照",
     "黄金ETF单位净值和联接证据不足以支持正式总收益比较","黄金行情及基金分红覆盖仅部分独立验证",
     "只建议预登记条件性验证，先补公司行动与成交核验"),
    ("F5", "non-synchronous observation","美元及人民币换算价格作异步探索，无海外全收益",
     "基金净值标签可条件描述，披露可得时点未知","场内报价可描述，暂不准入执行",
     "单列非同步描述，等总收益与可得时点核验"),
    ("F6", "descriptive only","无同口径全收益或可得时点",
     "净值证据与时钟不足","共同报价和拆分记录可描述，执行不具备",
     "不建议进入正式组合绩效主实验"),
    ("F7", "frozen execution scope","既有理论轮动与对照可按原定义复用",
     "不以基金净值替代原有执行","在原市场与策略时钟内具备历史模拟输入",
     "保留75/25冻结路径及其配对对照，其他定位待授权"),
]


def support_rows():
    for family, state, theory, hold, execution, recommendation in SUPPORT:
        yield dict(family=family, state=state, theory=theory, fund_hold=hold,
                   etf_execution=execution, recommendation=recommendation)
