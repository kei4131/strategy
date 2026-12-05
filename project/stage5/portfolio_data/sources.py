"""Parse captured provider payloads without modifying them."""

from dataclasses import dataclass, field
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

import pandas as pd

CUTOFF = pd.Timestamp("2026-12-04")
PRICE = ["open","high","low","close"]
CB_KEYS = {
    "cb_gov_3_5":"CFZS_03","cb_gov_5_7":"CFZS_04","cb_gov_total":"CFZS_00",
    "cb_gov_3_5_duration":"PJXJLFJQ_03","cb_broad_wealth":"CFZS_00","cb_broad_duration":"PJXJLFJQ_00",
}


def dated(frame, column="date"):
    va=pd.to_datetime(frame[column],format="mixed",errors="raise")
    result=frame.drop(columns=column).set_index(pd.DatetimeIndex(va,name="date"))
    return result.sort_index(kind="stable")


def daily_local_date(milliseconds):
    epochs=pd.to_numeric(pd.Index(milliseconds),errors="raise")
    return pd.to_datetime(epochs,unit="ms",utc=True).tz_convert("Asia/Shanghai").tz_localize(None).normalize()


@dataclass
class Payloads:
    folder: Path
    entries: list = field(init=False)
    used: set = field(default_factory=set,init=False)

    def __post_init__(self):
        self.entries=json.loads((self.folder/"source_attempts.json").read_text("utf-8"))
        self.records={item["id"]:item for item in self.entries}

    def read(self,name):
        item=self.records[name]
        if item.get("http")!=200:
            raise ValueError(f"Unavailable required payload {name}")
        with ZipFile(self.folder/"source_payloads.zip") as bundle:
            raw=bundle.read(name+".raw")
        if sha256(raw).hexdigest()!=item["sha256"]:
            raise ValueError(f"Source payload hash mismatch: {name}")
        self.used.add(name)
        return raw

    def quote(self,name,code,mode):
        data=json.loads(self.read(name))
        if name.startswith("em_"):
            reported=data["data"]
            if reported["code"]!=code:
                raise ValueError(f"Unexpected security in {name}")
            fields=["date","open","close","high","low","volume_lots","turnover_cny"]
            rows=[row.split(",") for row in reported["klines"]]
        else:
            reported=data["data"]["sh"+code]
            key = "day" if mode=="raw" else "hfqday"
            if key not in reported:
                raise ValueError(f"Unexpected adjustment key in {name}: {list(reported)}")
            fields=["date","open","close","high","low","volume_lots"]
            rows=[row[:6] for row in reported[key]]
        frame=dated(pd.DataFrame(rows,columns=fields))
        return frame.apply(pd.to_numeric,errors="raise")

    def bond(self,name):
        data=json.loads(self.read(name))
        values=data[CB_KEYS[name]]
        return pd.DataFrame({"close":pd.to_numeric(list(values.values()))},
            index=pd.DatetimeIndex(daily_local_date(list(values)),name="date")).sort_index()

    def csi(self,name):
        data=pd.DataFrame(json.loads(self.read(name))["data"])
        if "indexCode" not in data or set(data["indexCode"])!={"H00140"}:
            raise ValueError("Unexpected CSI index")
        return dated(data[["tradeDate","close"]],"tradeDate")

    def nav(self,code):
        raw=self.read("nav_"+code).decode("utf-8-sig")
        matched=re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);",raw)
        if not matched:
            raise ValueError(f"No data array for fund {code}")
        frame=pd.DataFrame(json.loads(matched.group(1)))
        return dated(pd.DataFrame({"date":daily_local_date(frame.x),"close":frame.y,
                                   "vendor_growth_pct":frame.equityReturn,"vendor_action_label":frame.unitMoney}))

    def actions(self,code):
        raw=self.read("div_"+code)
        tables=pd.read_html(StringIO(raw.decode("utf-8-sig")),match="权益登记日")
        t=tables[0]
        found=pd.to_datetime(t["除息日"],format="%Y-%m-%d",errors="coerce").notna()
        f=t[found]
        amounts=f["每10份分红"].str.extract(r"每10份派现金([\d.]+)元")[0].astype(float)/10
        if amounts.isna().any() or len(t[~found]) and not t.loc[~found,"除息日"].str.contains("暂无分红").all():
            raise ValueError(f"Unexpected dividend amount or date for {code}")
        return dated(pd.DataFrame(dict(date=f["除息日"],record_date=f["权益登记日"],pay_date=f["分红发放日"],
             dividend_per_old_share=amounts,shares_per_old_share=1.)))


def project_csv(path):
    return dated(pd.read_csv(path,encoding="utf-8-sig"))
