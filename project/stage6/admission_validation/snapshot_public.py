"""Targeted public NAV evidence. Full HTTP responses are retained locally."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"project/stage6/product_verification"))
import nav

OUTPUT=ROOT/"project/results_stage6/admission_validation"
PUBLIC=OUTPUT/"inputs"
RAW=OUTPUT/"raw"
DOMESTIC_ISSUER=("110026","004744","001512")
TARGETED=("007466","007467","007165","007166",*DOMESTIC_ISSUER)
URLS={
    "distributor":"https://fund.eastmoney.com/pingzhongdata/{c}.js",
    "actions":"https://fundf10.eastmoney.com/fhsp_{c}.html",
    "manager_history":"https://cdn.efunds.com.cn/market/2.0/his/{c}_all.js",
    "manager_recent":"https://cdn.efunds.com.cn/market/2.0/{c}_1y.js",
    "manager_page":"https://www.efunds.com.cn/Mobile/fund/{c}.shtml",
}


def collect():
    RAW.mkdir(exist_ok=True,parents=True)
    PUBLIC.mkdir(exist_ok=True,parents=True)
    payloads={}
    sources=[]
    for code in TARGETED:
        payload={}
        details=("distributor","manager_history","manager_recent","manager_page") if code in DOMESTIC_ISSUER else ("distributor","actions")
        for kind in details:
            url=URLS[kind].format(c=code)
            path=RAW/f"{code}_{kind}.gz"
            status="obtained"
            raw=b""
            try:
                if path.exists():
                    raw=gzip.decompress(path.read_bytes())
                else:
                    with urlopen(url,timeout=12) as response:
                        raw=response.read(1_500_001)
                    if not raw or len(raw)>1_500_000:
                        raise ValueError("invalid response size")
                    path.write_bytes(gzip.compress(raw,mtime=0))
                payload[kind]=raw.decode("utf-8-sig")
            except (ValueError,OSError) as e:
                status=f"not_obtained: {type(e).__name__}: {e}"
            sources.append(dict(code=code,part=kind,url=url,checked="2026-12-07",status=status,
                                raw_sha256=hashlib.sha256(raw).hexdigest() if raw else None, local_archive=path.name))
            time.sleep(.22)
        try:
            series,flags=nav.distributor_series(code,payload["distributor"])
            record={"third_party_NAV":series}
            if code in DOMESTIC_ISSUER:
                older=nav.official_series(code,payload["manager_history"],"all")
                recent=nav.official_series(code,payload["manager_recent"],"1y")
                both=older.keys() & recent.keys()
                if any(older[d]!=recent[d] for d in both):
                    raise ValueError("issuer file overlap conflict")
                _,annual=nav.manager_tables(payload["manager_page"],code)
                record.update(manager_points=dict(sorted((older|recent).items())),manager_annual=annual)
            else:
                actions=nav.action_rows(payload["actions"])
                if flags!=actions.keys():
                    raise ValueError("cash action dates differ from NAV markers")
                record.update(distributor_actions=actions)
            payloads[code]=record
        except (ValueError,KeyError,AttributeError) as e:
            payloads[code]={"unavailable":str(e)}
        print(code, sorted(payloads[code]),len(payloads[code].get("third_party_NAV",{})))
    nav.write_csv(PUBLIC,"public_source_hashes.csv",sources)
    facts=json.dumps(payloads,ensure_ascii=False,separators=(",",":"),default=str)
    (PUBLIC/"product_facts.json.gz").write_bytes(gzip.compress(facts.encode(),mtime=0))


if __name__=="__main__":
    collect()
