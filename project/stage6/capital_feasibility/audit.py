"""Independent hand-formula checks on selected generated rows."""
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[3];o=ROOT/"project/results_stage6/capital_feasibility"
x=pd.read_csv(o/"etf_feasibility.csv.gz",dtype={"tool_id":str});z=x[(x.tool_id=="159915")&(x.capital==1000)&(x.weight==.5)&(x.price_multiplier==1)&(x.commission_bp==3)&(x.minimum_commission==5)&(x.slip_bp==2)].iloc[0]
assert z.shares==200 and abs(z.notional-474)<1e-9
assert abs(z.commission-5)<1e-9 and abs(z.slippage-474*.0002)<1e-9
assert abs(z.idle-(500-474-5-474*.0002))<1e-9
y=pd.read_csv(o/"threshold_sensitivity.csv",dtype={"tool_id":str});t=y[(y.tool_id=="511010")&(y.price_multiplier==1)&(y.commission_bp==3)&(y.minimum_commission==5)&(y.slip_bp==2)&(y.weight==.1)&(y.cycle_ratio_threshold==.002)].iloc[0]
assert abs(t.first_lot_cash-(141.595*100+5+141.595*100*.0002))<1e-8
assert abs(t.first_lot_total_capital-t.first_lot_cash/.1)<1e-7
print("manual audit passed: 159915 budget conservation; 511010 first lot and 10% P=C/w")
