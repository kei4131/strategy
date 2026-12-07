"""Evidence-linked product cards and separate operations clocks."""
import json

from acquire import ROOT
from fees import MID_OTC, TERMS
from nav import write_csv

BASE_SOURCES = ROOT / "project/stage6/tool_selection/sources.json"
SHORT = "易方达中债1-3年政策性金融债指数证券投资基金"
CHINA = "华夏中债1-3年政策性金融债指数证券投资基金"
PROGRAM = {
    "512890": ("core", "2018-12-19", "2019-01-18", "312.87亿元；2026-09-30",
               "股票ETF；指数成份及备选为主体；允许少量非成份、债券、现金和套保；股息和行业集中",
               "现金分配以公告登记、除息及发放日；20/60工作日存续披露与处置，上市条件亦适用", "DIV_Q3|DIV_ETF|SSE_TRADE|SSE_CHARGE"),
    "159915": ("core", "2011-09-20", "2011-12-09", "650.43亿元；2026-09-30",
               "股票ETF；创业板指成份及备选为主体；基金允许有关股指衍生品；成长、估值、行业集中和跟踪风险",
               "可能现金分配；依法依合同终止或退市；一级申赎合同与二级买卖分开", "GROW_ETF|GROW_Q3|GROW_LIST|SZSE_TRADE"),
    "007364": ("core", "2019-12-03", "not_listed", "18.7518亿元；本份额；2026-09-30",
               "短期政策性金融债；债券≥80%基金资产，成份及备选≥80%非现金资产；可用回购与存款；非股票工具。期限桶非实测久期；利率、利差和流动性",
               "现金或再投资按份额公告及登记选项；净资产连续60工作日低于5000万元的合同终止触发；当前资料列A/C/T", "SHORT_A|SHORT_C_LATEST|SHORT_PROSPECTUS_LATEST|SHORT_CONTRACT_2025|SHORT_Q3|SHORT_DIV_26|SHORT_T_OPEN|SHORT_FIRST_OPEN|SALES"),
    "007365": ("core", "2019-12-03", "not_listed", "0.1742亿元；本份额；2026-09-30",
               "与007364共用组合和风险；不同净值、分红和销售服务费。C类规模不能用A+C合计冒充",
               "按C份额动作和净值计账；合同存续按基金整体条件", "SHORT_C_LATEST|SHORT_PROSPECTUS_LATEST|SHORT_C_PAGE|SHORT_Q3|SHORT_DIV_26|SHORT_T_OPEN|SHORT_FIRST_OPEN|SALES"),
    "511010": ("core", "2013-03-05", "2013-03-25", "52,076,287份；2026-09-30；份额数",
               "上证5年期国债指数；优化抽样，允许依法发行债券及货币市场工具；国债久期、利率及波动；信用结构与政金债不同",
               "有现金分配；监测200人/5000万元的低规模报告情形及退市条款；历史原价流动性不能推出盘中可成交性", "MID|MID_Q3|MID_LAUNCH|MID_DIV|SSE_CHARGE|SSE_TRADE"),
    "007466": ("same_exposure_link_A", "2019-07-15", "not_listed", "unknown_this_round",
               "目标512890，目标ETF占净资产至少90%；现金/短政府债下限及衍生套保；同风格，存在基准和执行差异",
               "现金分红或按公告再投；存续20/60工作日条件见概要；晚到净值或调整不能冒充二级成交", "DIV_A|DIV_LINK_DIV|SALES"),
    "007467": ("same_exposure_link_C", "2019-07-15", "not_listed", "unknown_this_round",
               "与007466共享联接资产池；服务费、短赎回和确认经济结果不同",
               "现金分红或按公告再投；产品变更公告优先", "DIV_C|DIV_LINK_DIV|SALES"),
    "110026": ("same_exposure_link_A", "2011-09-20", "not_listed", "99.23亿元；2026-09-30；产品层概览",
               "目标159915，目标ETF占净资产至少90%；联接仍有现金、跟踪、申赎差异",
               "现金或再投资依合同；联接变更、终止及目标ETF风险查当时公告", "GROW_A|GROW_C_LATEST|SALES"),
    "004744": ("same_exposure_link_C", "2017-06-02", "not_listed", "unknown_this_round",
               "与110026共用资产；本份额日期、费用和净值独立",
               "产品日期使用C类运作起始；不继承A份额早期净值", "GROW_C|GROW_C_LATEST|SALES"),
    "007165": ("same_index_other_manager_A", "2019-04-25", "not_listed", "unknown_this_round",
               "华夏同跟踪中债1–3年政金债，另可持国债、国债期货和回购；不同抽样及现金政策",
               "有独立分配公告；2026-10-08起A/C各类别单日1000万元上限，渠道可更严；未导入历史收益", "CHINA_A|CHINA_C|CHINA_LIMIT"),
    "007166": ("same_index_other_manager_C", "2019-04-25", "not_listed", "unknown_this_round",
               "与007165同底层但费用独立；与007365并非同一基金份额",
               "分配须看C类，合约及渠道待逐笔核；不进入本轮A/C计算", "CHINA_C|CHINA_LIMIT"),
    "511580": ("different_exposure_short_etf", "unknown_this_round", "unknown_this_round", "unknown_this_round",
               "2024转换后为0–3年国债及政金债；包含不同发行人及期限下限；保守2024-12-31新敞口锚",
               "禁止拼接旧标的、沿用上市/停复牌公告及公司行动。未计为短政金债等价", "TRANSITION|TRANSITION_2"),
    "511520": ("different_exposure_long_bond", "unknown_this_round", "unknown_this_round", "unknown_this_round",
               "7–10年政金债；期限较长，发行人类型不同于511010；允许国债期货等",
               "按产品公告认定分红；不计为同风险替代", "LONG"),
    "001512": ("different_benchmark_medium_bond_otc", "2015-07-08", "not_listed", "22.06亿元；2026-09-30",
               "中债3–5年期国债指数；可持政金债、回购、国债期货和存款；国债期限短于部分5年指数样本，交易和估值时钟也不同",
               "有现金或再投资选项；更新合同/终止按管理人公告；净值按有效申请日，未作独立完整历史核验", "MID_OTC|MID_OTC_Q3|SALES"),
    "511020": ("different_exposure_treasury_etf", "unknown_this_round", "unknown_this_round", "unknown_this_round",
               "平安中证5–10年期国债活跃券，关键期限和流动性筛选不同于511010；合同允许相应衍生品和其他债券",
               "同为国债方向候选，久期与交易门槛须另核；未用于八阶段数表", "MID_ALT"),
    "020035": ("excluded_liquidated_link", "2013-03-07", "not_listed", "closed",
               "历史511010联接A；旧产品导航仍可出现，清算报告覆盖真实状态",
               "2018-10-16最后运作，10-17起清算；020036同属已清算基金", "MID_LIQUIDATION"),
    "030572": ("announced_share_variant_outside_sample", "unknown_first_effective_NAV", "not_listed", "pre_open",
               "007364/007365所在基金新增T类；按公告2026-12-24开始日常业务",
               "2026-12-07尚未开放；本轮不建净值、不假定服务费优惠可获", "SHORT_T_OPEN"),
}
EXTRA = {
    "SSE_TRADE": ("上交所交易规则2026年修订", "https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml", "2026-04-24", "核ETF证券交易时段、撤单、回转；费用及交收分层"),
    "SZSE_TRADE": ("深交所交易规则2026年修订", "https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html", "2026-04-24", "核竞价、撤单及交收前卖出；配合SZSE_LOT"),
    "SSE_CHARGE": ("上交所公开收费表", "https://www.sse.com.cn/services/tradingservice/charge/ssecharge/c/c_20230818_5725343.shtml", "公开滚动表", "基金竞价经手费0.004%双向，货币ETF及债券ETF暂免；会员费用层，不直接外加给账户"),
    "SZSE_CHARGE": ("深圳证券交易所收费明细", "https://www.szse.cn/marketServices/deal/payFees/index.html", "公开滚动表", "实际账户含费或单列待对账；本轮只作规则入口"),
    "GROW_LIST": ("易方达创业板ETF上市通知", "https://www.szse.cn/disclosure/notice/fund/t20111207_516231.html", "2011-12-07", "2011-12-09上市"),
    "GROW_C_LATEST": ("易方达创业板联接C更新概要", "https://www.efunds.com.cn/Mobile/fund/004744.shtml", "滚动页；2026-12-07访问", "费用档位及持仓组成；逐渠道确认时钟待核"),
    "SHORT_PROSPECTUS_LATEST": ("政金债A/C/T更新招募全文", "https://cdn.efunds.com.cn/owch/data/bulletin/20261130/易方达中债1-3年政策性金融债指数证券投资基金更新的招募说明书.pdf", "2026-11-30", "PDF物理页33–39、68–69：费率、未知价、FIFO、最低额、T+1/T+7、T类适用返还"),
    "SHORT_CONTRACT_2025": ("政金债更新招募2025合同证据", "https://cdn.efunds.com.cn/owch/data/bulletin/20250827/易方达中债1-3年政策性金融债指数证券投资基金更新的招募说明书.pdf", "2025-08-27", "申赎、1元/直销柜台档、T+7内支付及异常；历史版本，与最新费表分开"),
    "SHORT_C_LATEST": ("政金债C更新概要", "https://cdn.efunds.com.cn/owch/data/bulletin/20261130/易方达中债1-3年政策性金融债指数证券投资基金（易方达中债1-3年政金债指数C）基金产品资料概要更新.pdf", "2026-11-30", "份额、投资、0.15/0.05/0.10%和6/7日赎回档"),
    "SHORT_C_PAGE": ("政金债C管理人页", "https://www.efunds.com.cn/Mobile/fund/007365.shtml", "动态页面", "日净值、分配、年度、现有及新份额公告"),
    "SHORT_DIV_26": ("政金债A/C现金分红公告", "https://cdn.efunds.com.cn/owch/data/bulletin/20261016/易方达中债1-3年政策性金融债指数证券投资基金分红公告.pdf", "2026-10-16", "10-19除息；A每份0.0045元，C每份0.0036元；10-20发放"),
    "SHORT_T_OPEN": ("易方达T类份额业务开放公告", "https://cdn.efunds.com.cn/owch/data/bulletin/20261130/易方达基金管理有限公司关于旗下部分基金T类基金份额开放日常申购、赎回、转换和定期定额投资业务的公告.pdf", "2026-11-30", "合同修订生效为11-30；030572计划12-24开放，独立确认适用渠道"),
    "MID_LAUNCH": ("511010上市与一级业务公告", "https://www.gtfund.com/contents/2013/3/20-41aabf3b11534c378107c4bd3ddd78a1.html", "2013-03-20", "2013-03-25二级上市及债券ETF当日回转"),
    "MID_DIV": ("511010分红公告", "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-20/511010_20260320_Y87H.pdf", "2026-03-20", "登记、除息、发放分列，按真实持份确认"),
    "MID_LIQUIDATION": ("管理人清算报告（巨潮资讯）", "https://static.cninfo.com.cn/finalpage/2018-11-30/1205641288.PDF", "2018年清算报告", "020035清算；页面导航不能证明继续存续"),
    "DIV_LINK_DIV": ("红利低波联接分红公告", "https://static.cninfo.com.cn/finalpage/2025-02-12/1222516254.PDF", "2025-02-12", "A/C代码、现金和再投资可查可赎时钟"),
    "CHINA_A": ("华夏007165管理人页", "https://www.chinaamc.com/fund/007165/index.shtml?source=click", "动态页面", "身份、风险、历史及公开申购入口"),
    "CHINA_C": ("华夏007166产品概要", "https://www.chinaamc.com/upload/resources/file/2026/06/16/b9f1c31c22704d8385d54e08f0315ca8.pdf", "2026-06-16", "同指数但允许国债及国债期货；短端同类测试候选"),
    "CHINA_LIMIT": ("华夏007165/6限额公告", "https://www.chinaamc.com/upload/resources/file/2026/09/30/118f43f3ba32407e86f656e2592c5248.pdf", "2026-09-30", "2026-10-08施行；各类别累计1000万元"),
    "DEPOSIT_INS": ("国务院存款保险条例", "https://xzfg.moj.gov.cn/front/law/detail?LawID=419", "2015-02-17", "第五条：法定覆盖及同机构限额"),
    "MONEY_RULE": ("证监会与人民银行货币基金互联网销售赎回意见", "https://www.csrc.gov.cn/csrc/c100028/c1001271/content.shtml", "2018-06-01", "快速提现是可提供的渠道服务，单人单基金单机构每日至多1万元，普通赎回独立"),
    "SHORT_FIRST_OPEN": ("政金债A/C开放日常申购、赎回和转换公告", "https://static.cninfo.com.cn/finalpage/2019-12-21/1207184671.PDF", "2019-12-21", "2019-12-24开放，各类网上直销/代销一元起；披露与受理日期区分"),
    "MID_OTC": ("易方达001512管理人产品资料", "https://www.efunds.com.cn/Mobile/fund/001512.shtml", "动态页面", "3–5年国债，标准0.8%首档，0/7/365/730日赎回档；渠道最低及实际限购待核"),
    "MID_OTC_Q3": ("易方达001512第三季度报告", "https://cdn.efunds.com.cn/owch/data/bulletin/20261027/易方达中债3-5年期国债指数证券投资基金2026年第3季度报告.pdf", "2026-10-27", "产品和实际债券范围、快照规模"),
    "MID_ALT": ("平安国债活跃券ETF公开产品", "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID=511020", "公开滚动表", "中证5–10年期国债活跃券，不等价于上证5年期国债"),
    "SALES": ("证监会公募销售费用规定", "https://www.csrc.gov.cn/csrc/c100028/c7606047/content.shtml", "2025-12-31", "2026-01-01施行；赎回与超过一年销售服务费、存量整改应按产品版本核对"),
}
EFFECTIVE = {"SALES": "2026-01-01", "CHINA_LIMIT": "2026-10-08",
             "SHORT_FIRST_OPEN": "2019-12-24", "GROW_LIST": "2011-12-09", "MID_LAUNCH": "2013-03-25", "SHORT_T_OPEN": "2026-12-24"}
OPTIONAL = {
    "510300": "国内宽基分支；由红利切换为大盘宽基敞口，需要独立准入",
    "460300": "国内宽基场外A类替代，执行按净值",
    "006131": "国内宽基场外C类替代，执行按净值",
    "518880": "人民币Au99.99，黄金价格风险；非矿业股或债券；原分支保留",
    "000216": "黄金ETF联接A，目标ETF和现金组合；产品渠道及费率待核",
    "000217": "黄金ETF联接C，目标ETF和现金组合；产品渠道及费率待核",
    "513500": "标普500 QDII；FX、限额、不同交易时钟；停一级申赎不证明停二级",
    "050025": "标普500联接A；查QDII跨市与人民币可用日期",
    "006075": "标普500联接C；查QDII跨市与人民币可用日期",
}


def sources(output):
    inherited = json.loads(BASE_SOURCES.read_text(encoding="utf-8"))
    entries = [dict(id=s["id"], title=s["title"], url=s["url"], published=s["file_date"],
                    effective=s.get("verified_rule_effective_date"), obtained=s["checked"],
                    mapped_by="product_cards.csv / execution_contract.csv", provision=s["finding"])
               for s in inherited]
    entries.extend(dict(id=k,title=v[0],url=v[1],published=v[2],effective=EFFECTIVE.get(k),obtained="2026-12-07",
                        mapped_by="product_cards.csv / execution_contract.csv",provision=v[3])
                   for k,v in EXTRA.items())
    write_csv(output, "contract_sources.csv", entries)
    return {x["id"] for x in entries}


def analyse(output):
    source_ids = sources(output)
    tools = {t["code"]: t for t in json.loads(TERMS.read_text(encoding="utf-8"))}
    tools["001512"] = dict(MID_OTC, full_name="易方达中债3-5年期国债指数证券投资基金",
                           manager="易方达基金管理有限公司",benchmark="中债3–5年期国债指数",
                           kind="open_end_fund",share="single_share")
    selected = list(PROGRAM) + list(OPTIONAL)
    cards, clocks = [], []
    for code in selected:
        t = tools.get(code, {})
        tier, formed, listed, scale, portfolio, events, proofs = PROGRAM.get(
            code, ("existing_optional", "prior_catalog", "check_existing_listing", "unknown_this_round",
                   OPTIONAL.get(code), "公告逐日核，历史边界继承D", "|".join(t.get("source_ids", []))))
        assert set(proofs.split("|")) <= source_ids
        full = t.get("full_name") or ("平安中证5-10年期国债活跃券交易型开放式指数证券投资基金" if code=="511020" else SHORT if code == "030572" else CHINA if code in {"007165","007166"}
                                      else "国泰上证5年期国债交易型开放式指数证券投资基金联接基金")
        manager = t.get("manager") or ("平安基金管理有限公司" if code=="511020" else "易方达基金管理有限公司" if code=="030572" else
                                       "华夏基金管理有限公司" if code in {"007165","007166"} else "国泰基金管理有限公司")
        if not manager.endswith("有限公司"):
            manager = ({"易方达":"易方达基金管理有限公司","华泰柏瑞":"华泰柏瑞基金管理有限公司","国泰":"国泰基金管理有限公司"}).get(manager, manager)
        kind = t.get("kind", "ETF" if code=="511020" else "open_end_fund")
        share = t.get("share", {"007165":"A","007166":"C","020035":"A","030572":"T"}.get(code))
        market = kind=="ETF"
        quote = "exchange_quotes; no fill depth verified" if market else "subscription_NAV; no live execution quote"
        limits = "参见交易所及一级清单；实际券商委托、可用和可取未知" if market else "限购、追加及销售渠道逐笔核"
        if code in ("007364", "007365"):
            limits = "2026-11-30招募：代理/网上首次和追加均1元；柜台首5万元、追加1000元；实际渠道待核"
        elif code=="001512":
            limits = "最小金额和追加未按当前账户证实；适配仅以1元作为透明情景"
        elif code in ("007165","007166"):
            limits = "2026-10-08起A/C各类别累计1000万；实际最小金额及渠道待核"
        state = "closed_liquidated" if code=="020035" else "future_scheduled" if code=="030572" else (
            "observed_operating; account_status_unknown" if tier!="existing_optional" else "inherited_candidate; current_broker_or_sales_status_unknown")
        cards.append(dict(code=code,full_name=full,manager=manager,fund_type=kind,share=share,research_tier=tier,
                          inception_or_share_start=formed,listed=listed,public_state=state,
                          benchmark=t.get("benchmark","中证5–10年期国债活跃券指数" if code=="511020" else "中债1–3年政策性金融债指数" if code!="020035" else "511010"),
                          investments_and_risk=portfolio,distribution_change_termination=events,
                          size_and_date=scale,liquidity_evidence=quote,buy_unit=t.get("lot",100 if market else None),minimum_first_additional_and_limit=limits,
                          management_bp=t.get("management_bp"),custody_bp=t.get("custody_bp"),service_bp=t.get("service_bp"),
                          first_subscription_band_bp=t.get("entry_bp"),redemption_days_bp=json.dumps(t.get("redemption_steps")),
                          evidence_ids=proofs,checked="2026-12-07",user_permission="unknown"))
        clock = "SSE_TRADE|SSE_CHARGE" if market and code!="159915" else "SZSE_TRADE|SZSE_LOT|SZSE_CHARGE" if market else proofs
        if market:
            cross = code in ("513500", "518880")
            turnover = ("same_session_bond_sse_rule" if code.startswith("51") and code in {"511010","511520","511580","511020"}
                        else "public_category_rules_and_instrument_eligibility" if cross else "next_session_equity_rule")
            application = "9:15起按所属场所/委托类型；竞价时刻与券商接单分开；二级盘后固定价另核"
            state_time = "交易所委托回报、逐笔成交与证券交收分别入账"
            receive = "成交后形成结算权利，按结算回报确认；先行券商余额可用不得替代现金交收"
        else:
            turnover = "confirmed_shares_plus_registrar_redemption_permission"
            application = "有效开放日销售渠道截止前；未知价按有效T日该份额净值；跨境依双市场及公告"
            state_time = "先受理，再登记确认与实扣；受理与成交或赎回确认不等价"
            receive = ("2026-11-30招募正常T+1登记确认，T+2可查；赎回款T+7内支付；实到账和权限另核"
                       if code in ("007364","007365") else "尚未开始日常申赎" if code=="030572" else "产品、登记机构、代销、银行各时间戳；未查账户实际"
                       if code!="020035" else "清算关闭，无新申赎")
        clocks.append(dict(code=code,mechanism="etf_secondary" if market else "otc_subscription_redemption",
                           clock_source_ids=clock,application_cutoff=application,
                           accepted_and_confirmed=state_time,eligible_resale=turnover,
                           debit_timestamp="actual cash debit independently matched; reservation earlier differs",
                           payment_and_credit=receive,trade_cash_permission="unknown_account_evidence_required",
                           withdraw_permission="unknown_account_evidence_required",cancel_and_delay=(
                               "未成交余量依场所撤单窗口；集合禁撤，已成交不可逆；临停/涨跌停/异常保持状态"
                               if market else "允许撤销以销售规定为准；确认后不可假设能撤；巨额赎回、节假日、失联按原申请核对"),
                           incomplete_status="freeze affected budget; reconcile original id; do not blindly duplicate",
                           unit_or_price_clock="actual fills; posted NAV not fill" if market else "share class + valuation_date + amount; price unknown before publication",
                           simulated_relation="D7 uses stage checks; actual permissions distinct from B2 simulated clocks"))
    cards.extend([
        dict.fromkeys(cards[0]) | dict(code="BANK_DEPOSIT",full_name="银行存款（制度类别）",research_tier="confirmed_reserve_category",
            public_state="channel-specific",investments_and_risk="银行存款本息与流动性；同一存款人在同一家投保机构本息限额合计50万元",
            evidence_ids="DEPOSIT_INS",checked="2026-12-07"),
        dict.fromkeys(cards[0]) | dict(code="MONEY_FUND",full_name="货币市场基金（制度类别）",research_tier="confirmed_reserve_supplement",
            public_state="channel-specific",investments_and_risk="基金净值/收益、渠道快速赎回与正常赎回分开；不按存款处理",
            evidence_ids="MONEY_RULE",checked="2026-12-07"),
    ])
    write_csv(output,"product_cards.csv",cards)
    write_csv(output,"execution_contract.csv",clocks)
    return len(cards),len(clocks)
