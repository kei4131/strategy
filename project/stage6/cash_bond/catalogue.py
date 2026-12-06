"""Point-in-time checked product catalogue; never selects by historical returns."""
from __future__ import annotations
import argparse
from pathlib import Path
import pandas as pd

CHECKED = "2026-12-06"

CASH = [
    dict(category="银行活期存款", example="工商银行个人活期/建设银行挂牌", principal="适用存款保险，同一存款人同一投保机构本息合计限额50万元", return_source="合同利息；建行2025-05-20活期挂牌0.05%，非本研究日的实时成交价", risk="机构超限额风险、通胀、账户或支付渠道故障", min_cny="工行示例1元", normal_access="银行卡或柜面取用；实际转账及大额取现以渠道规则为准", fast_access="不属于基金快速赎回", weekend="通常可电子转账，但具体渠道/风控及大额现金预约可能限制", early_cost="无定期提前支取利息损失", role="生活资金基础与应急储备即时层候选", source="https://www.icbc.com.cn/page/721852544103252002.html | https://ch1.ccb.com/chn/2025-05/19/article_2025051919535715176.shtml"),
    dict(category="银行定期存款", example="工商银行个人整存整取", principal="适用存款保险，同机构本息合并限额50万元", return_source="合同锁定利率；不同期限/存入日不同，不能用当前利率补历史收益", risk="提前支取利息损失、银行及通胀风险", min_cny="工行示例50元", normal_access="到期支取；具体渠道和预约要求需核对", fast_access="提前支取不是无成本快速赎回", weekend="线上/线下办理及到账依银行渠道", early_cost="未到期支取部分按支取日活期挂牌利率计息，依产品规则", role="使用日期可预计的专项储备候选；不代替即时资金", source="https://www.gd.icbc.com.cn/page/721852502588030985.html"),
    dict(category="货币市场基金", example="易方达天天理财货币A 000009", principal="非存款、不保本", return_source="短期存款/同业存单/回购/短债等；官方概要2016-25各年收益1.21%至4.01%，非承诺", risk="信用、流动性、估值偏离、赎回限制", min_cny="按基金及渠道核验，未统一确认", normal_access="开放日申请，确认及银行卡到账逐渠道核对", fast_access="T+0是可暂停的增值服务；单产品单渠道单自然日不高于1万元", weekend="普通赎回交易日安排，节假日可延后；快取依服务协议", early_cost="一般无申购赎回费；极端流动性条件下可能有强制赎回费；费用已内扣", role="非即时储备的流动性/收益补充候选；应急1–2自然日需实际渠道验证", source="https://cdn.efunds.com.cn/owch/data/bulletin/20260519/%E6%98%93%E6%96%B9%E8%BE%BE%E5%A4%A9%E5%A4%A9%E7%90%86%E8%B4%A7%E5%B8%81%E5%B8%82%E5%9C%BA%E5%9F%BA%E9%87%91%EF%BC%88%E6%98%93%E6%96%B9%E8%BE%BE%E5%A4%A9%E5%A4%A9%E7%90%86%E8%B4%A7%E5%B8%81A%EF%BC%89%E5%9F%BA%E9%87%91%E4%BA%A7%E5%93%81%E8%B5%84%E6%96%99%E6%A6%82%E8%A6%81%E6%9B%B4%E6%96%B0.pdf?from=person | https://www.csrc.gov.cn/csrc/c100028/c1001271/content.shtml"),
    dict(category="现金管理类银行理财", example="建信理财安鑫按日（仅对照）", principal="非存款、不保本；代销银行不保证兑付", return_source="投资货币市场工具及短期债务；单品实际历史收益未取齐", risk="净值、信用、流动性、管理人及销售渠道", min_cny="该产品具体份额及渠道需核对", normal_access="产品说明书示例T+1工作日确认并到账", fast_access="示例单渠道单产品单自然日快取不超1万份，非法定义务且可暂停", weekend="工作日确认；周末节假日不能等同即时现金", early_cost="费率及开放日按份额/产品说明书，未统一核实", role="对照研究，尚未批准作储备安全基础", source="https://ccb.com/cn/html1/finance/23/02/21/AX2.pdf | https://www.nfra.gov.cn/cn/view/pages/ItemDetail.html?docId=989851"),
]

BONDS = [
    dict(category="短久期国债及政金债", code="511580", share="ETF", name="招商中证国债及政策性金融债0-3年ETF", inception="2024-07-17变更后", asset_comp="国债及政策性金融债0-3年指数；2022原产品为政金债3-5年，历史不能直接拼成同一风险类别", data="未取得变更后已审计经济收益序列", fee="管理0.15%+托管0.05%；二级佣金/价差另计", scale="以最新季报核对；未逐日核实", source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-02-06/511580_20260206_SS7Q.pdf"),
    dict(category="短久期国债及政金债", code="007364", share="A类场外", name="易方达中债1-3年政金债指数A", inception="2019-12-03", asset_comp="指数成份及备选政策性金融债、回购及存款；不投其他债券", data="官方产品及定期报告；完整分红调整净值未取得", fee="管理0.15%+托管0.05%；A类标准申购<100万元0.4%，赎回依持有期", scale="2026-06-30官方页约23.41亿元（基金整体）", source="https://cdn.efunds.com.cn/owch/data/bulletin/20260212/%E6%98%93%E6%96%B9%E8%BE%BE%E4%B8%AD%E5%80%BA1-3%E5%B9%B4%E6%94%BF%E7%AD%96%E6%80%A7%E9%87%91%E8%9E%8D%E5%80%BA%E6%8C%87%E6%95%B0%E8%AF%81%E5%88%B8%E6%8A%95%E8%B5%84%E5%9F%BA%E9%87%91%EF%BC%88%E6%98%93%E6%96%B9%E8%BE%BE%E4%B8%AD%E5%80%BA1-3%E5%B9%B4%E6%94%BF%E9%87%91%E5%80%BA%E6%8C%87%E6%95%B0A%EF%BC%89%E5%9F%BA%E9%87%91%E4%BA%A7%E5%93%81%E8%B5%84%E6%96%99%E6%A6%82%E8%A6%81%E6%9B%B4%E6%96%B0.pdf?from=person"),
    dict(category="中久期国债及政金债", code="511010", share="ETF", name="国泰上证5年期国债ETF", inception="2013-03-05;上市2013-03-25", asset_comp="上证5年期国债指数；成份/备选国债不低于净值90%，允许其他债券/货币工具", data="既有审计经济收益2013-03-25至2026-12-04", fee="管理0.15%+托管0.05%；二级佣金/价差另计", scale="2026Q3报告份额52,076,287份，规模/深度与份额不同", source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-19/511010_20260319_W8OE.pdf"),
    dict(category="中久期国债及政金债", code="511260", share="ETF", name="国泰上证10年期国债ETF", inception="2017-08-04", asset_comp="上证10年期国债指数；具体持仓逐期核对", data="未取得分红调整后完整经济收益", fee="产品费用待逐期核对；二级费用另计", scale="待核", source="https://www.sse.com.cn/disclosure/fund/etflist/detail.shtml?fundid=511260"),
    dict(category="长久期国债及政金债", code="511520", share="ETF", name="富国中债7-10年政金债ETF", inception="2022-08-19;上市2022-10-25", asset_comp="7-10年政策性金融债；指数券和备选券不低于净值90%及非现金80%", data="既有审计经济收益2022-10-25至2026-12-04", fee="管理0.15%+托管0.05%；二级佣金/价差另计", scale="待最新季报核对", source="https://www.fullgoal.com.cn/wbs-file/fund_report/20260323/CN_50100000_511520_FA010080_20260003.pdf"),
    dict(category="长久期国债及政金债", code="511090", share="ETF", name="鹏扬中债30年期国债ETF", inception="2023-05-19;上市2023-06-13", asset_comp="30年期国债指数，抽样复制；亦允许国债期货", data="未取得分红调整后完整经济收益", fee="待核", scale="2026Q1报告约1.71亿份（份额非资产规模）", source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-17/511090_20260317_86ON.pdf"),
    dict(category="短债基金", code="006646", share="A类场外", name="汇添富短债债券A", inception="2018-12-13", asset_comp="2026-06-30企业短融65.91%、中票13.36%、金融债20.96%（其中政金债11.16%），并非无信用风险国债", data="单位净值+8次分红调整；2018-12-13至2026-12-04；与官方2018-24年回报核对", fee="管理0.30%+托管0.10%；标准申购<100万元0.40%；赎回<7天1.5%、7-29天0.1%、>=30天0", scale="2026-06-30基金总份额约17.21亿份，非A类单独规模", source="https://www.99fund.com/main/products/pofund/006646/fundnav.shtml | https://www.99fund.com/announcement/zx/upload/2026/20260828/639ce3d6614f47d9b72d97b27912a0ba.pdf | https://www.99fund.com/main/products/pofund/006646/fundrate.shtml"),
    dict(category="中长期纯债基金/信用债补充", code="270048", share="A类场外", name="广发纯债债券A", inception="2012-12-12", asset_comp="2026Q3国债2.31%、金融债36.25%（政金13.34%）、企业债16.32%、中票31.33%；无股票持仓", data="官方季报，未取得完整分红调整历史净值", fee="管理0.30%+托管0.10%；申购赎回按最新份额概要/渠道", scale="2026Q3基金整体期末资产净值约371.52亿元，非A类独有", source="https://www.gffunds.com.cn/jjgg/dqgg/202610/P020261027326409544815.pdf"),
    dict(category="信用债ETF扩展", code="511200", share="ETF", name="华夏上证基准做市公司债ETF", inception="2025-01-16;上市2025-02-07", asset_comp="指数券/备选券不低于净值90%且非现金80%；另可投其他债和信用衍生品", data="新产品样本短，未取得可比经济收益", fee="待核", scale="待核", source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-05-29/511200_20260529_VZXO.pdf"),
]

CONSTRAINTS = [
    dict(tool="活期存款（工行示例）", minimum="1元起存", unit="人民币金额", buy_fee="无证券申购佣金", sell_fee="无赎回费", ongoing_fee="无基金管理费", settlement="按银行账户及转账渠道；不等于必然随时可跨行到账", spread_premium="无交易所折溢价", fee_status="银行规则示例", source="https://www.icbc.com.cn/page/721852544103252002.html"),
    dict(tool="整存整取（工行示例）", minimum="50元起存", unit="人民币金额", buy_fee="无证券申购佣金", sell_fee="提前支取部分按活期挂牌利率计息", ongoing_fee="无基金管理费", settlement="到期或提前支取依银行渠道", spread_premium="无交易所折溢价", fee_status="银行规则示例", source="https://www.gd.icbc.com.cn/page/721852502588030985.html"),
    dict(tool="货币基金000009 A", minimum="销售渠道待核", unit="份额与金额依销售文件", buy_fee="通常0；该份额概要0", sell_fee="通常0，满足法定流动性条件可能强制赎回费", ongoing_fee="管理0.33%+托管0.10%+销售服务0.25%，已从净值扣除", settlement="普通赎回按合同；T+0快取为增值服务且单产品单渠道单日限额1万元", spread_premium="场外无交易所价差", fee_status="产品概要+监管规则", source="https://cdn.efunds.com.cn/owch/data/bulletin/20260519/%E6%98%93%E6%96%B9%E8%BE%BE%E5%A4%A9%E5%A4%A9%E7%90%86%E8%B4%A7%E8%B4%A7%E5%B8%81%E5%B8%82%E5%9C%BA%E5%9F%BA%E9%87%91%EF%BC%88%E6%98%93%E6%96%B9%E8%BE%BE%E5%A4%A9%E5%A4%A9%E7%90%86%E8%B4%A7%E8%B4%A7%E5%B8%81A%EF%BC%89%E5%9F%BA%E9%87%91%E4%BA%A7%E5%93%81%E8%B5%84%E6%96%99%E6%A6%82%E8%A6%81%E6%9B%B4%E6%96%B0.pdf?from=person"),
    dict(tool="建信理财安鑫按日", minimum="1元起购，1元递增", unit="份额赎回0.01份递增", buy_fee="产品及销售协议", sell_fee="产品及销售协议", ongoing_fee="按产品说明书逐项核验", settlement="普通T+1工作日确认到账；快取1万份/自然日/渠道，非合同保证", spread_premium="场外无交易所价差", fee_status="2026年第3版产品示例", source="https://ccb.com/cn/html1/finance/23/02/21/AX2.pdf"),
    dict(tool="国债ETF 511010", minimum="二级市场买入100份", unit="100份买入手；最低申赎篮子另行规定", buy_fee="券商佣金依合同；本研究仅模拟3bp/笔最低5元+2bp滑点", sell_fee="券商佣金依合同", ongoing_fee="管理0.15%+托管0.05%，已反映于净值", settlement="债券ETF交易和资金交收依交易所及券商", spread_premium="实际盘口及折溢价未取得，不计入模拟2bp之外真实值", fee_status="产品费率已核，券商费率人工假设", source="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-19/511010_20260319_W8OE.pdf"),
    dict(tool="政金债ETF 511520", minimum="二级市场买入100份", unit="100份买入手；最低申赎篮子另行规定", buy_fee="券商佣金依合同；本研究仅模拟3bp/笔最低5元+2bp滑点", sell_fee="券商佣金依合同", ongoing_fee="管理0.15%+托管0.05%，已反映于净值", settlement="债券ETF交易和资金交收依交易所及券商", spread_premium="实际盘口及折溢价未取得", fee_status="产品费率已核，券商费率人工假设", source="https://www.fullgoal.com.cn/wbs-file/fund_report/20260323/CN_50100000_511520_FA010080_20260003.pdf"),
    dict(tool="短债基金006646 A", minimum="管理人渠道示例1元，其他渠道待核", unit="场外金额申购，小数份额", buy_fee="标准申购<100万元0.40%；渠道折扣不计", sell_fee="<7天1.5%；7-29天0.1%；>=30天0", ongoing_fee="管理0.30%+托管0.10%，已反映于净值", settlement="场外未知价申赎；示例渠道最快T+2但实际银行到账须核", spread_premium="无二级盘口，净值公布有滞后", fee_status="产品费率已核，渠道金额/到账仅示例", source="https://www.99fund.com/main/products/pofund/006646/fundrate.shtml"),
    dict(tool="1-3年政金债指数007364 A", minimum="销售渠道待核", unit="场外金额申购，小数份额", buy_fee="标准申购<100万元0.40%", sell_fee="<7天1.5%；>=7天0", ongoing_fee="管理0.15%+托管0.05%，已反映于净值", settlement="场外未知价申赎，确认/到账依渠道", spread_premium="无二级盘口", fee_status="产品概要", source="https://www.efunds.com.cn/Mobile/fund/007364.shtml"),
    dict(tool="广发纯债270048 A", minimum="销售渠道待核", unit="场外金额申购，小数份额", buy_fee="标准申购<100万元0.80%", sell_fee="<7天1.5%；7-364天0.1%；1-2年0.05%；>=2年0", ongoing_fee="管理0.30%+托管0.10%，已反映于净值", settlement="场外未知价申赎，确认/到账依渠道", spread_premium="无二级盘口", fee_status="2026-06产品概要；2026-11更新待复核", source="https://pdf.dfcfw.com/pdf/H2_AN202606221823718091_1.pdf"),
]
CONSTRAINTS[2]["source"] = CASH[2]["source"].split(" | ")[0]


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(CASH).assign(checked=CHECKED).to_csv(out / "cash_tools.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(BONDS).assign(checked=CHECKED).to_csv(out / "bond_candidates.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(CONSTRAINTS).assign(checked=CHECKED).to_csv(out / "product_constraints.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
