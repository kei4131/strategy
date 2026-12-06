"""Illustrative constant-price complete-round-trip costs, not a NAV backtest."""
from pathlib import Path
import pandas as pd

CAPITALS=[500,1000,1500,3000,5000,10000,30000,50000,100000]
DAYS=[6,7,29,30,90,180,365,730]

def fund(budget,days,rate=.004):
    net=budget/(1+rate); buy=budget-net; sell=net*(.015 if days<7 else 0)
    return dict(notional=net,net_investment=net,buy_cost=buy,sell_cost=sell,slippage=0,idle_cash=0,holding_cost="included_in_nav_not_rededucted",total=buy+sell)

def etf(budget,price,commission_bp=3,slippage_bp=2,floor=5):
    lots=int(budget//(price*100))
    while lots:
        amount=lots*100*price; fee=max(floor,amount*commission_bp/10000); slip=amount*slippage_bp/10000
        if amount+fee+slip<=budget: break
        lots-=1
    amount=lots*100*price
    fee=max(floor,amount*commission_bp/10000) if lots else 0; slip=amount*slippage_bp/10000
    return dict(notional=amount,net_investment=amount,buy_cost=fee+slip,sell_cost=fee+slip,slippage=2*slip,idle_cash=budget-amount-fee-slip,holding_cost="included_in_price_not_rededucted",total=2*(fee+slip))

def main():
    repo=Path(__file__).resolve().parents[3]; out=repo/"project/results_stage6/asset_research_b2"
    f=pd.read_csv(repo/"project/results_stage5/portfolio_data/market/511010_unadjusted.csv"); price=float(f.loc[f.date=="2026-12-04","close"].iloc[0])
    rows=[]
    for total in CAPITALS:
      for fraction in [0.1,0.2,0.3,0.5,1.]:
       b=total*fraction
       for days in DAYS:
        for tool,entry in [("007364_A",fund(b,days)),("511010",etf(b,price))]:
         net=entry["net_investment"]; rows.append(dict(tool=tool,total_capital=total,budget_fraction=fraction,budget=b,holding_days=days,price=price if tool=="511010" else None,**entry,cost_pct_net=entry["total"]/net if net else None,cost_pct_budget=entry["total"]/b,assumption="constant prices; 3bp commission, CNY5 minimum, 2bp slippage; 007364 A standard 0.4% entry, 1.5% redemption under 7d"))
    pd.DataFrame(rows).to_csv(out/"transaction_cost_examples.csv",index=False,encoding="utf-8-sig")
if __name__=="__main__": main()
