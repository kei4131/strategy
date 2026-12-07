"""Interpretive evidence tables and a summary-only figure for review."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# These judgments are based on descriptive evidence. C status is research discussion only.
FUNCTION_ROWS = [
 ("红利低波","基础或防御性权益","较明确历史功能","单一权益波动较低；Q1配置简单","本身仍有权益回撤；与创业板相关会升高","权益同步下跌、风格集中","E01_M1、E04_M1","512890; 场外渠道证据另核","低至中","历史穿透不足，可保留简单权益候选"),
 ("创业板","成长扩展","明显环境依赖","可增加风格差异","E04相对E01的三年回撤改善仅约16%窗口","成长和宽基高度同向、估值回撤","E04_M1、E05_M1","159915，同冻结执行边界","中","成长扩展，关注权益总风险"),
 ("沪深300","国内基础权益或替代部分成长","条件性指数证据","E10替成长的样本风险下降有重复性","E10替红利时风险反复增加","与创业板高度同向","E10_M1、E11_M1","H00300未全量独立核验；510300无新账本","低至中","只作理论结构与待核工具"),
 ("中期国债","降低组合波动与部分防御","较明确历史功能但环境依赖","Q1/Q2债券相对现金三段均有利","股债同跌；利率上升或债券独跌","收益率上升、资金不足一手","Q1_B50_M1、Q2_B50_M1、P4","511010固定历史报价与整数手","中","作为债券候选、区分久期"),
 ("短期政金债","低波动债券候选","条件性净值证据","007364已核验年度可描述","不等同中期国债；不能直接替换主试验","基金披露、申赎与费用变化","policy_verified_years.csv","007364 A类渠道起购/时钟待核","中","进一步核对曲线敏感性与可用渠道"),
 ("黄金","非股债价格风险、可选分散","条件性且明显环境依赖","样本内相对现金有收益差","近期集中；A4替债加深损失","贵金属与股债同跌、实际工具成本","gold_label_GQ1_B10_AU_M1、A4","Au99.99代理；518880行动与执行未完整核验","中至高","只作可选扩展条件研究"),
 ("海外宽基","地域与币种分散","理论功能合理；正式执行证据不足","已归档三种异步关系和币种差","不能解释为严格同步或完整总收益","美元/人民币、异步估值、QDII额度","overseas_reuse.csv","513500等仍限历史描述","高","保留全收益、时点和工具补证"),
 ("海外成长","海外行业/成长暴露扩展","证据不足","理论上引入地域差异","可与成长权益共同受风险偏好冲击；本轮无正式绩效","行业集中、币种及披露","paused_branches.csv","相关工具和点时可用性待核","高","先核重合再谈分散功能"),
 ("投资池现金","提高机动性或降低权益投入","模型功能明确","零息模型下P5不因债跌损失","不获取债券收益、购买力及账户条件另议","实际现金收益、可用时间及资金规则不同","Q1_C50_M1、P5","仅模拟内部现金","低","流动性功能可以单列"),
 ("冻结轮动","独立、核心内部或卫星权益候选","历史结果条件性，长期机制不足","R2相对匹配静态袖套存在历史超额","三次切换、阶段集中、等待与摩擦，短窗亦落后","关键切换失效或未成交，股内暴露重复","R2、R4、rotation_phases.csv","现有ETF历史执行，真实约束另核","高","允许只研究跟踪，保持可选"),
]
FUNCTION_COLUMNS=["asset","function","evidence_status","support","counterexample","failure_conditions",
                  "study_refs","tool_mapping","complexity","open_issue_or_future_value"]


CARDS = [
 ("K1","简单基础","一类核心权益或内部现金辅助","E01_M1,E03_M1","B2权益内部单资产100%",
  "模块少；基础权益用途清楚","单一风格风险，沪深300核验证据仍限","只要求基本功能且能容忍权益波动",
  "股票同跌或风格长期逆风","512890；沪深300先保留理论","T2简化证据；按实时报价和账户规则",
  "低","可讨论","可以；可维持原结构","风险预算和产品证据","可进入下一阶段设计讨论"),
 ("K2","基础股债","核心权益＋中期国债或现金控制","Q1_B50_M1,Q1_C50_M1,Q2_B50_M1",
  "50/50代表，B2另有75/25及25/75参考","三段国债相对现金均有利","P4股债同跌时目标组合−19%，现金对照−15%",
  "明确久期、流动性和预算","利率冲击、一手预算不足",
  "511010，现金对照；短政金债须独立论证","T3；6.3.3-B 1,500–100,000元观察点，不设门槛",
  "低至中","现金能简化，功能变化须明示","可以；无需强制升级","真实账户成本、可得资金","可进入下一阶段设计讨论"),
 ("K3","国内风格扩展","红利、创业板及沪深300","E04_M1,E05_M1,E10_M1,E11_M1,E12_M1",
  "B2原权益内部替换权重","宽基替成长的日频滚动风险改善有重复性","替红利的反例；相关性与持仓会重合",
  "能解释替换谁、为什么替换","风格相关性上升，工具执行待证",
  "512890、159915；H00300理论输入","T2/T3活动量映射，510300未进入工具账本","中",
  "可缩回单风格","可以；无需逐级增资产","同期成分权重及宽基工具","有条件进入下一阶段设计讨论"),
 ("K4","黄金扩展","基础股债＋少量非股债价格敞口","gold_label_GQ1_B10_AU_M1,gold_label_GQ1_E10_AU_M1",
  "本轮10%；B2旧5/20%只作敏感性","对等现金的样本边际收益为正","近期贡献集中；A4替债更差",
  "明确替代对象并保留价格代理范围","黄金与股债同跌、持有成本","Au99.99；518880工具未准入",
  "T6/T7为复杂度和一手情景","中至高","可省略该模块","可选扩展","黄金工具行动、时钟和投资成本","仅条件性扩展候选"),
 ("K5","海外扩展","海外宽基或成长研究候选","overseas_reuse.csv,paused_branches.csv","无正式权重实验",
  "可讨论地域和币种差异","异步、缺总收益及披露，无组合验证","齐备全收益、发布时间和工具规则",
  "无法同步及QDII交易约束","513500/QDII限描述","T7渠道分析不能证明产品准入","高",
  "可省略","证据完善后可重审","海外全收益、汇率、真实披露与产品","证据不足，暂缓正式配置讨论"),
 ("K6","可选动态","静态股债内加轮动袖套或仅跟踪","R0,R2,R3,R4",
  "动态占整体0–50%的前序模拟","样本历史超额，部分匹配对照下分散","阶段集中、初始等待、成交限制和额外费用",
  "与静态比较、保留冻结状态","关键切换缺失及小额执行偏差","159915/512890加已有债券工具",
  "5.3-B及5.4.4–5.4.5，不比例换算","高","可直接保留静态、只跟踪","四种定位均可选",
  "独立历史/前瞻和现实执行","仅条件性研究讨论"),
 ("K7","多功能综合","可能同时含股、债、黄金和海外","gold_label_GQ2_P10_AU_M1,overseas_reuse.csv",
  "仅已有国内子结构的研究权重","多种功能可以模块化组合","海外未准入、真实工具与管理负担叠加",
  "分模块证据、可拆分和便于退出","复杂度和实际数据条件超过资源","多个渠道与销售条件","T6/T7仅复杂度类比",
  "高","宜拆分或省略待核模块","可按功能扩展","跨市场行动与管控；再评估边际贡献","暂保留研究，不进入实际配置设计"),
]
CARD_COLUMNS=["structure","purpose","candidate_components","traceable_examples","weight_research_scope",
    "favorable_evidence","counterexamples","prerequisites","failure_modes","tool_mapping","capital_evidence",
    "complexity","small_capital_simplification","expandability","open_items","C_discussion_status"]


def tables():
    return pd.DataFrame(FUNCTION_ROWS,columns=FUNCTION_COLUMNS),pd.DataFrame(CARDS,columns=CARD_COLUMNS)


def figure(summary,bond,rot,public):
    fig,axs=plt.subplots(1,2,figsize=(11,4.4),layout="constrained")
    selection=[("E10_M1","E04_M1","Broad for dividend"),("E10_M1","E05_M1","Broad for growth"),
               ("Q1_B50_M1","Q1_C50_M1","Bonds for cash"),
               ("gold_label_GQ1_B10_AU_M1","gold_label_GQ1_B10_C_M1","Gold for cash"),
               ("R2","R2_EQ","Rotation vs static")]
    series=[]
    for a,b,label in selection:
        q=summary.query("candidate == @a and baseline == @b and window == 252").iloc[0]
        series.append([q.return_wins,q.vol_improves,q.mdd_improves])
    ax=axs[0]
    data=np.array(series)*100
    ax.imshow(data,aspect="auto",cmap="YlGnBu",vmin=0,vmax=100)
    ax.set_xticks(range(3),["Higher CAGR","Lower vol.","Smaller drawdown"])
    ax.set_yticks(range(len(selection)),[name for _,_,name in selection])
    for (i,j),value in np.ndenumerate(data):
        ax.text(j,i,f"{value:.0f}%",ha="center",va="center",color="white" if value>65 else "#172629")
    ax.set_title("252-session historical windows")
    ax=axs[1]
    stress=bond.query("id in ['Q1_B50_M1','Q1_C50_M1'] and weights_at=='target'")
    for i,(key,label,color) in enumerate([("Q1_B50_M1","50% equity + bonds","#26767A"),
                                         ("Q1_C50_M1","50% equity + cash","#B86848")]):
        w=stress.loc[stress.id.eq(key)].sort_values("scenario")
        ax.bar(np.arange(len(w))+(i-.5)*.32,w.return_shock*100,.32,label=label,color=color)
    ax.set(xticks=range(5),xticklabels=["P1","P2","P3","P4","P5"],ylabel="One-time shock (%)",
           title="Same equity budget, different shock exposure")
    ax.legend(frameon=False)
    fig.suptitle("B3 robustness | historical windows and artificial shocks")
    fig.savefig(public/"robustness_comparisons.png",dpi=170)
    plt.close(fig)
