"""Research candidates are not approved products; unknown is never zero."""
import pandas as pd
from quality_b21 import OUT,ROOT

def main():
 assets=[
 ("reserve_deposit","银行存款","生活保障及储备安全基础","银行与存款保险额度、提前支取","制度资料","利率和银行依赖","核心研究候选"),
 ("reserve_money","货币基金","储备流动性及收益补充","非保本、赎回限制","制度资料","限额及渠道变化","核心研究候选"),
 ("reserve_wealth","现金管理理财","储备对照研究","非保本、净值及流动性","概念研究","产品特定","扩展研究候选"),
 ("bond_short_credit","短债信用","投资低波动","信用利差和流动性","B部分年度核验","非储备资金","核心研究候选"),
 ("bond_short_policy","1-3年政金债","投资低波动与分散","利率和政策金融债风险","B部分年度核验","净值非保本","核心研究候选"),
 ("bond_mid_gov","中期国债","风险分散","利率与期限","A已审查历史ETF","未来相关性不确定","核心研究候选"),
 ("bond_policy","政金债","风险分散","久期和利率风险","A已审查历史ETF","对冲能力不稳定","核心研究候选"),
 ("broad300","沪深300","基础权益","A股及集中风险","C价格指数","价格非总收益","核心研究候选"),
 ("broad500","中证500","基础权益","中盘和波动","C价格指数","价格非总收益","核心研究候选"),
 ("broada500","中证A500","基础权益","行业和市场风险","B/C部分年度","发布前回溯","核心研究候选"),
 ("dividend","红利低波","防御性权益","行业、股息及估值风险","A ETF历史","权益非储备","核心研究候选"),
 ("growth","创业板","成长权益","成长估值及回撤","A ETF历史","集中与高波动","核心研究候选"),
 ("us500","标普500","地域分散","美元汇率与美股","B/C","跨市场异步","有条件研究候选"),
 ("us100","纳斯达克100","地域与成长","美股与科技集中","B/C","非全球宽基","有条件研究候选"),
 ("gold","黄金现货","非股债风险分散","金价、汇率、回撤","B/C","不保证避险","核心研究候选"),
 ("global","全球宽基","扩展地域分散","全球权益汇率","D","数据不足","扩展研究候选"),
 ("reits","基础设施REITs","扩展资产","经营、估值、流动性","D","非固定收益","扩展研究候选") ]
 a=pd.DataFrame(assets,columns=['asset_id','underlying','potential_function','risks','evidence_grade','limits','candidate_status']);a['historical_evidence_reference']='06-第六阶段/6.3.2-B2/6.3.2-B2-2资产统计与关系研究报告.md';a['risk_overlap']='待按对应资产研究资料核对';a['research_scope']='研究候选，非正式准入';a['open_questions']='详见B2-2证据限制';a.to_csv(OUT/'b2_3_assets.csv',index=False,encoding='utf-8-sig')
 core=[('活期存款','reserve_deposit','银行活期','存款','无','渠道合同'),('定期存款','reserve_deposit','银行定期','存款','无','渠道合同'),('货币基金','reserve_money','货币基金','场外基金','按产品','渠道合同'),('现金理财','reserve_wealth','现金管理理财','理财','按产品','渠道合同'),('006646','bond_short_credit','短债基金A','场外基金','A','https://www.99fund.com/main/products/pofund/006646/fundrate.shtml'),('007364','bond_short_policy','1-3年政金债A','场外基金','A','https://www.efunds.com.cn/Mobile/fund/007364.shtml'),('007365','bond_short_policy','1-3年政金债C','场外基金','C','https://www.efunds.com.cn/Mobile/fund/007365.shtml'),('511010','bond_mid_gov','国债ETF','ETF','ETF','https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-19/511010_20260319_W8OE.pdf'),('511520','bond_policy','政金债ETF','ETF','ETF','https://www.fullgoal.com.cn/wbs-file/fund_report/20260323/CN_50100000_511520_FA010080_20260003.pdf'),('510300','broad300','沪深300ETF','ETF','ETF','https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-11-24/510300_20261124_2XJH.pdf'),('510500','broad500','中证500ETF','ETF','ETF','https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/510500_20260331_Q394.pdf'),('159338','broada500','中证A500ETF','ETF','ETF','https://static.cninfo.com.cn/finalpage/2026-08-12/1225468166.PDF'),('022448','broada500','中证A500ETF联接A','联接基金','A','https://e.gtfund.com/Etrade/Jijin/view/id/022448'),('022449','broada500','中证A500ETF联接C','联接基金','C','https://st.gtfund.com/pis/www/CN_50010000_022448_FA010070_20240002_022449_20241023_090000_01.pdf'),('512890','dividend','红利低波ETF','ETF','ETF','project/results_stage5/portfolio_data/README.md'),('159915','growth','创业板ETF','ETF','ETF','project/results_stage5/portfolio_data/README.md'),('513500','us500','标普500ETF','QDII ETF','ETF','https://www.bosera.com/column/infoDetail.do?classid=0002000200020005&infoid=2976356'),('050025','us500','标普500ETF联接A','QDII联接','A','https://www.bosera.com/column/infoDetail.do?classid=0002000200020005&infoid=2976356'),('006075','us500','标普500ETF联接C','QDII联接','C','https://www.bosera.com/column/infoDetail.do?classid=0002000200020005&infoid=2976356'),('513100','us100','纳斯达克100ETF','QDII ETF','ETF','https://www.sse.com.cn/disclosure/fund/announcement/c/new/2022-01-04/513100_20220104_1_0U96WMU8.pdf'),('518880','gold','黄金ETF','ETF','ETF','https://huaan.com.cn/news/2026-08-11/239455_1.shtml'),('000216','gold','黄金ETF联接A','联接基金','A','https://huaan.com.cn/news/2026-08-11/239455_1.shtml'),('000217','gold','黄金ETF联接C','联接基金','C','https://huaan.com.cn/news/2026-08-11/239455_1.shtml')]
 t=pd.DataFrame(core,columns=['code','asset_id','name','form','share','source']);t['underlying']=t.asset_id.map(a.set_index('asset_id').underlying);t['candidate_status']=t.asset_id.map(a.set_index('asset_id').candidate_status);t['actual_channel_verified']='未核验';t['checked']='2026-12-06';t['minimum']='未知_依产品及渠道';t['unit']=t.form.apply(lambda x:'100份买入；零股卖出按交易规则核验' if 'ETF' in x and '联接' not in x else '未知_渠道和产品');
 for c in ['inception','listing','buy_fee','sell_fee','management_fee','custody_fee','sales_service_fee','holding_restrictions','confirmation_settlement','subscription_limits','data_quality']:t[c]='未知_详见来源及后续核验'
 for code,v in {'007364':('0.4%标准','不足7日1.5%，其余0','0.15%','0.05%','0'), '007365':('0','不足7日1.5%，其余0','0.15%','0.05%','0.10%'), '000216':('0.6%标准','不足7日1.5%，7日至不足1年0.1%，其余0','0.50%','0.10%','0'), '000217':('0','不足7日1.5%，7日至不足30日0.1%，其余0','0.50%','0.10%','0.35%'), '050025':('1.2%标准','不足7日1.5%，7日至不足2年0.5%，2至不足3年0.25%，其余0','未知','未知','0'), '006075':('0','不足7日1.5%，其余0','未知','未知','0.35%')}.items():
  t.loc[t.code.eq(code),['buy_fee','sell_fee','management_fee','custody_fee','sales_service_fee']]=v
 t.to_csv(OUT/'b2_3_tools.csv',index=False,encoding='utf-8-sig');print('assets',len(a),'tools',len(t))
if __name__=="__main__":main()
