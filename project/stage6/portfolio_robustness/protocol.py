"""Fixed B3 protocol. Importing this module does not read results or paths."""
BASE="03f2df6df49908127cd0a3cff3616e52ea6c77aa"
B2_PREREG="da92ca7"
CUTOFF="2026-12-04"
PERIODS=(("2019–2020","2019-01-01","2020-12-31"),
         ("2021–2023","2021-01-01","2023-12-31"),
         ("2024–截止","2024-01-01",CUTOFF))
WINDOWS=(252,504,756)
STEP=21
CORR_WINDOWS=(63,126,252)
BOND_SHOCKS={"P1":(-.20,.02,0.),"P2":(-.20,0.,0.),"P3":(-.20,-.03,0.),
             "P4":(-.30,-.08,0.),"P5":(0.,-.08,0.)}
GOLD_SHOCKS={"A1":(-.20,0.,.10),"A2":(-.20,0.,-.15),"A3":(0.,-.08,-.15),
             "A4":(-.30,-.08,-.20),"A5":(0.,0.,-.10)}
DURATIONS=(1,3,5,8)
RATE_SHOCK_BPS=(50,100,200)
RATES_THRESHOLD_BPS=20
EQUITY_DRAWDOWN=-.10
CAPITALS=(1500,5000,10000,30000,50000,100000)
STYLE=(("E10","E04"),("E10","E05"),("E11","E05"),("E12","E06"),("E04","E01"),("E07","E01"))
BOND=tuple((f"Q{i}_B50",f"Q{i}_EQ100") for i in range(1,5))+tuple(
    p for i in (1,2) for p in ((f"Q{i}_B50",f"Q{i}_C50"),(f"Q{i}_C50",f"Q{i}_EQ100")))
GOLD=tuple((f"gold_label_{g}_{s}10_AU",b)
           for g in ("GQ1","GQ2") for s in "BEP"
           for b in (f"gold_label_{g}_BASE",f"gold_label_{g}_{s}10_C"))
GOLD_WEEK=tuple((a.replace("gold_label","gold_week"),b.replace("gold_label","gold_week")) for a,b in GOLD)
ROT=tuple((r,f"{r}_{s}") for r in ("R2","R4") for s in ("D75","G75","EQ"))+(
     ("R1","R0"),("R3","R1"),("R3","R0"),("R2","R0"),("R4","R0"),("S5_B","R0"),("S5_D","R0"))
SLEEVE=("R2_EQ","R3_EQ","R4_EQ")
ROT_PHASES=("R2","R3","R4")
M2_PAIRS=STYLE+BOND+GOLD+GOLD_WEEK
REINIT=("E04","E05","E10","E11","Q1_B50","Q1_C50","Q2_B50","Q2_C50",
        "gold_label_GQ1_B10_AU","gold_label_GQ1_B10_C","gold_label_GQ2_E10_AU","gold_label_GQ2_E10_C")
SINGLE=("E02_M1","E03_M1","REF_GOV_WEALTH","REF_L4_B")
COMPANY_ACTIONS="B2_economic_or_existing_frozen_ledger"
PAUSED={
    "C_and_D":"未启动",
    "L4_annual_and_integer_stress_R2_R4":"保留前序研究证据与实验口径，不推算真实整数手或延迟的整体CAGR",
    "L4_gold_510300":"缺历史行动或点时执行证明",
    "overseas_formal_performance":"缺经济全收益与同步可得时钟",
    "lookthrough_overlap":"缺同期成份及权重",
    "out_of_sample":"同一历史，正式前瞻未开展",
}


def comparisons():
    return [(a+"_"+mode,b+"_"+mode,kind) for mode in ("M1","M2")
            for kind,group in (("style",STYLE),("bond",BOND),("gold",GOLD),("gold_week",GOLD_WEEK))
            for a,b in group] + [(a,b,"rotation") for a,b in ROT]


def ids():
    return sorted({key for a,b,_ in comparisons() for key in (a,b)} | set(SINGLE))


def estimated():
    # Conservative ceiling assumes all daily paths start in Jan 2019 and have no gaps.
    daily_pairs=sum(k!="gold_week" for _,_,k in comparisons())
    return dict(selected_ids=len(ids()),registered_pairs=len(comparisons()),new_historical_strategy_paths=0,
                period_reinitializations=len(REINIT)*2,
                rolling_pair_window_upper_bound=daily_pairs*sum((1920-n)//STEP+1 for n in WINDOWS),
                bond_shocks=len(BOND_SHOCKS),gold_shocks=len(GOLD_SHOCKS),
                duration_cases=len(DURATIONS)*len(RATE_SHOCK_BPS))
