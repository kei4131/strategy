"""Read and verify the reviewed B1 and 5.4.2 snapshots in place."""
import hashlib
import json
from pathlib import Path

import pandas as pd

from .protocol import CUTOFF, ASSETS, L1, MAIN_START, MAIN_END

ROOT=Path(__file__).resolve().parents[3]
B1="project/results_stage6/multi_asset_data/"
PB="project/results_stage5/portfolio_base/"
FREEZE="project/results_stage4/frozen_baseline.json"
FROZEN="project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/"
FROZEN_BOOK="cc2ce75e9e3906c81d414b0ec2b3f313260cd069"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified(path, expected):
    actual=digest(path)
    if actual!=expected:
        raise ValueError(f"Hash mismatch for {path.name}")
    return actual


def verify(cache, private):
    m=json.loads((ROOT/(B1+"manifest.json")).read_text(encoding="utf8"))
    if m["cutoff"]!=CUTOFF or m.get("audit_revision")!="6.3.4-B1-R1":
        raise ValueError("Unexpected reviewed data manifest")
    recorded={}
    for name,expected in m["inputs"].items():
        p=cache/name[1:] if name.startswith("@") else ROOT/name
        recorded[name]=verified(p,expected)
    for key,prefix,base in [("private_outputs","private:",private),("code", "b1-code:",ROOT/"project/stage6/multi_asset_data"),
                            ("code_dependencies","",ROOT),("public_outputs","b1-public:",ROOT/B1)]:
        for name,expected in m[key].items():
            recorded[prefix+name]=verified(base/name,expected)
    z=json.loads((ROOT/FREEZE).read_text(encoding="utf8"))
    if z["strategy_version"]!="rotation-75-stage3-frozen-v1":
        raise ValueError("Invalid frozen strategy")
    frozen={FROZEN+name:sha for name,sha in z["frozen_input_files"].items()}
    for field in ("code_files_sha256","stage4_files_sha256"):
        frozen.update({"project/"+name:sha for name,sha in z[field].items()})
    for name,expected in frozen.items():
        recorded[name]=verified(ROOT/name,expected)
    return recorded,len(frozen)


class Data:
    def __init__(self,cache,private):
        self.private=private
        self.hashes,self.freeze_count=verify(cache,private)
        self.hashes[B1+"manifest.json"]=digest(ROOT/(B1+"manifest.json"))
        self.hashes[FREEZE]=digest(ROOT/FREEZE)
        self.calendar=pd.DatetimeIndex(pd.read_csv(private/"CN_frozen_calendar.csv",parse_dates=["date"]).date)
        self.us_calendar=pd.DatetimeIndex(pd.read_csv(private/"XNYS_modeled_calendar.csv",parse_dates=["date"]).date)
        self.metadata=pd.read_csv(ROOT/(B1+"sequence_metadata.csv")).set_index("series")
        self.release=json.loads((ROOT/(PB+"release_manifest.json")).read_text(encoding="utf8"))
        self.hashes[PB+"release_manifest.json"]=digest(ROOT/(PB+"release_manifest.json"))

    def points(self, name):
        if self.metadata.at[name,"status"]!="processed":
            raise ValueError(f"Series blocked: {name}")
        z=pd.read_csv(self.private/(name+"_levels.csv.gz"),parse_dates=["date"]).set_index("date").level
        if z.index.has_duplicates or not z.index.is_monotonic_increasing or (z.dropna()<=0).any():
            raise ValueError(f"Invalid points: {name}")
        return z

    def increments(self,name):
        return pd.read_csv(self.private/(name+"_returns.csv.gz"),parse_dates=["start","end"])

    def tracked(self, name, **kwargs):
        path=ROOT/name
        expected=self.release["sha256"].get(name)
        self.hashes[name]=verified(path,expected) if expected else digest(path)
        return pd.read_csv(path,**kwargs)

    def panel(self, gold=False):
        cols=list(ASSETS if gold else ASSETS[:-1])
        # Theory and gold price are deliberately admitted only in separate panels.
        if any(self.metadata.at[L1[k],"layer"]!=("L4" if k=="C" else "L1") for k in cols):
            raise ValueError("Mixed data layer in the theoretical panel")
        result=pd.concat({k:self.points(L1[k]) for k in cols},axis=1)
        dates=self.calendar[(self.calendar>=MAIN_START)&(self.calendar<=MAIN_END)]
        result=result.reindex(dates)
        core=result.drop(columns=["A"],errors="ignore")
        if core.isna().any().any() or len(core)!=1921:
            raise ValueError("Unexpected domestic panel gap or span")
        if gold:
            result=result.dropna()
        if result.index[0]!=dates[0] or result.index[-1]!=dates[-1]:
            raise ValueError("Missing the preregistered period endpoint")
        return result
