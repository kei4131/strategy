"""Hash verified B2 path reader and exact same-interval admission."""
from dataclasses import dataclass
import json

import numpy as np
import pandas as pd

from stage6.portfolio_marginal.data import Data, ROOT, digest, verified
from stage6.portfolio_marginal.engine import eligible_intervals
from stage6.portfolio_marginal.protocol import CAPITAL
from . import protocol as p

PUB="project/results_stage6/portfolio_marginal/"
DOC="06-第六阶段/6.3.4-B3/"


@dataclass
class Path:
    id: str
    dates: pd.DatetimeIndex
    starts: pd.DatetimeIndex
    nav: np.ndarray
    values: pd.DataFrame
    pnl: pd.DataFrame
    risk: np.ndarray
    signature: tuple
    initial: float = CAPITAL

    @property
    def previous(self):
        return np.r_[self.initial,self.nav[:-1]]

    @property
    def returns(self):
        return self.nav/self.previous-1


def make_path(id_,table,frequency,panel,mechanism,calendar):
    dates=pd.DatetimeIndex(table.date)
    starts=pd.DatetimeIndex(table.interval_start)
    if not dates.is_unique or not dates.is_monotonic_increasing or not pd.isna(starts[0]) or (
            not starts[1:].equals(dates[:-1])):
        raise ValueError(f"Invalid internal path endpoints: {id_}")
    mask=eligible_intervals(dates,calendar,frequency)
    if panel.startswith("L4"):
        mask[0]=True
    values=table.filter(like="value_").dropna(axis=1,how="all").rename(columns=lambda k:k[6:])
    pnl=table.filter(like="pnl_").dropna(axis=1,how="all").rename(columns=lambda k:k[4:])
    nav=table.nav.to_numpy()
    if not np.isfinite(nav).all() or np.min(nav)<=0 or values.isna().any().any() or pnl.isna().any().any():
        raise ValueError(f"Invalid valuation or attribution: {id_}")
    np.testing.assert_allclose(values.sum(axis=1),nav,atol=1e-6,rtol=0)
    np.testing.assert_allclose(pnl.sum(axis=1),np.diff(np.r_[CAPITAL,nav]),atol=1e-6,rtol=0)
    fee=(3,2) if panel.startswith("L4") else (0,0)
    return Path(id_,dates,starts,nav,values,pnl,mask,(panel,frequency,"CNY",mechanism,fee))


def require_pair(a,b):
    if not a.dates.equals(b.dates) or not a.starts.equals(b.starts):
        raise ValueError("different valuation/return endpoints")
    if not np.array_equal(a.risk,b.risk):
        raise ValueError("different return eligibility masks")
    if a.initial!=b.initial or a.signature!=b.signature:
        raise ValueError("different capital, research layer, currency, frequency, fee or mechanism")


def endpoint_digest(case):
    data=np.column_stack([case.dates.to_numpy().astype("datetime64[ns]").view("int64"),
                          case.starts.to_numpy().astype("datetime64[ns]").view("int64"),case.risk])
    import hashlib
    return hashlib.sha256(data.astype("<i8").tobytes()).hexdigest()


class Inputs:
    def __init__(self,cache,b1,b2):
        self.b2=b2
        self.source=Data(cache,b1)
        self.hashes=dict(self.source.hashes)
        self.calendar=self.source.calendar
        self.freeze_count=self.source.freeze_count
        mpath=ROOT/(PUB+"manifest.json")
        self.manifest=json.loads(mpath.read_bytes())
        self.hashes[PUB+"manifest.json"]=digest(mpath)
        if self.manifest["cutoff"]!=p.CUTOFF or self.manifest["canonical_paths"]!=254:
            raise ValueError("Unreviewed B2 manifest")
        for name,sha in self.manifest["inputs"].items():
            if name in self.source.hashes:
                if sha!=self.source.hashes[name]:
                    raise ValueError(f"B2/B1 manifest disagreement: {name}")
            else:
                self.hashes[name]=verified(ROOT/name,sha)
        for key,base,prefix in (
            ("public_outputs",ROOT/PUB,PUB),("private_outputs",b2,"b2_private:"),
            ("code",ROOT/"project/stage6/portfolio_marginal","project/stage6/portfolio_marginal/"),
            ("code_dependencies",ROOT,""),
        ):
            for name,sha in self.manifest[key].items():
                self.hashes[prefix+name]=verified(base/name,sha)
        for name in ("正式预登记.md","参数与配对.json"):
            self.hashes[DOC+name]=digest(ROOT/(DOC+name))
        self.performance=pd.read_csv(ROOT/(PUB+"performance.csv")).set_index("id")
        self.aliases=pd.read_csv(ROOT/(PUB+"experiment_aliases.csv")).set_index("id").effective_id.to_dict()

    def tracked(self,name,**kwargs):
        file=ROOT/name
        self.hashes[name]=digest(file)
        return pd.read_csv(file,**kwargs)

    def load(self,ids):
        canonical={self.aliases.get(id_,id_) for id_ in ids}
        rows={}
        for name in self.manifest["private_outputs"]:
            if not name.endswith("_paths.csv.gz"):
                continue
            for z in pd.read_csv(self.b2/name,parse_dates=["date","interval_start"]).groupby("id",sort=False):
                if z[0] in canonical:
                    rows[z[0]]=z[1].reset_index(drop=True)
        views={}
        for id_ in ids:
            m=self.performance.loc[id_]
            case=make_path(id_,rows[self.aliases.get(id_,id_)],m.frequency,m.panel,m.mechanism,self.calendar)
            if len(case.nav)!=m.n or case.risk.sum()!=m.risk_n:
                raise ValueError(f"Recorded and reconstructed risk sample differ: {id_}")
            if case.dates[-1]>pd.Timestamp(p.CUTOFF):
                raise ValueError(f"Date after the research cutoff: {id_}")
            views[id_]=case
        return views
