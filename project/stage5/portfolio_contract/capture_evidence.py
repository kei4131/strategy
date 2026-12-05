import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sse_page="https://www.sse.com.cn/disclosure/fund/announcement/index.shtml"
gt_page="https://www.gtfund.com/product/productlist/zhishu/511010/index.html"
sep_official="https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-09-15/511010_20260915_H5ST.pdf"
sources=[
    ("notice_dec_2025","https://www.sse.com.cn/disclosure/fund/announcement/c/new/2025-12-23/511010_20251223_0M89.pdf",{}),
    ("notice_sep_2026_mirror","https://money.finance.sina.com.cn/fund/go.php/vAkFundInfo_JJGKXX/q/5553062.phtml",{}),
    ("csrc_sep_2026","https://eid.csrc.gov.cn/fund/disclose/instance_show_pdf_id.do",{"instanceid":"1578624"}),
    ("sse_notice_search",sse_page,{}),
    ("fund_manager_product",gt_page,{}),
    ("fund_manager_news","https://www.gtfund.com/product/productlist/zhishu/511010/news/index.html",{}),
    ("fund_manager_dividends","https://www.gtfund.com/product/productlist/zhishu/511010/fenhong/index.html",{}),
    ("sse_notice_public_js","https://www.sse.com.cn/xhtml/home/2021public/querySearch/search_fundInformation_2021.js",{}),
    ("sse_sep_catalog","https://query.sse.com.cn/commonQuery.do",{
        "isPagination":"true","pageHelp.pageSize":25,"pageHelp.pageNo":1,"pageHelp.beginPage":1,
        "pageHelp.endPage":1,"pageHelp.cacheSize":1,"type":"inParams","sqlId":"COMMON_PL_JJXX_JJGG_NEW_L",
        "TITLE":"分红公告","SECURITY_CODE":"511010","BULLETIN_TYPE":"","OTHER_TYPE":"",
        "START_DATE":"2026-09-14","END_DATE":"2026-09-17","DATE_DESC":1,"DATE_ASC":"","CODE_DESC":"","CODE_ASC":""}),
    ("rules_2013","https://www.sse.com.cn/lawandrules/guide2025/jjznlc/c/c_20130402_10798198.shtml",{}),
    ("rules_2023","https://www.sse.com.cn/lawandrules/sselawsrules2025/repeal/rules/c/c_20250612_10824490.shtml",{}),
    ("rules_2026","https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml",{}),
    ("exchange_fees_2026","https://www.sse.com.cn/lawandrules/sselawsrules2025/charge/c/c_20261127_10839274.shtml",{}),
    ("listing_511520","https://www.fullgoal.com.cn/upload/fck/userfiles/file/1666173061732-fgzz7-10nzcxjrzjyxkfszszqtzjjssjyggs.pdf",{}),
    ("rules_2023_attachment","https://www.sse.com.cn/lawandrules/sselawsrules2025/repeal/rules/c/10824490/files/dcbe58edb194451d93f19b1f7dd8fb4c.docx",{}),
    ("rules_2026_attachment","https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/10816482/files/e3a3b98e36894edca77841837936e006.docx",{}),
    ("exchange_fees_2026_attachment","https://www.sse.com.cn/lawandrules/sselawsrules2025/charge/c/10839274/files/c30bf3aa825644b18b53091c234154fd.docx",{}),
    ("secondary_cash_2022","https://etf.sse.com.cn/fund/learning/knowledge/c/5704296.shtml",{}),
]


def fetch(folder,item):
    key,url,params=item
    at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    record=dict(name=key,url=url,params=params,requested_at=at)
    try:
        r=requests.get(url,params=params,headers={"User-Agent":"Mozilla/5.0","Referer":sse_page},timeout=13)
        data=r.content
        if r.ok:
            name=key+(".pdf" if data.startswith(b"%PDF-") else ".docx" if url.endswith(".docx") and data.startswith(b"PK") else ".raw")
            (folder/name).write_bytes(data)
            record["local_file"]=name
        record.update(http=r.status_code,bytes=len(data),sha256=sha256(data).hexdigest(),
                      content_type=r.headers.get("content-type",""),resolved_url=r.url)
    except requests.RequestException as exc:
        record["error"]=str(exc)
    return record


def main():
    parser=argparse.ArgumentParser(description="Capture public 5.4.1-B evidence")
    parser.add_argument("folder",type=Path)
    folder=parser.parse_args().folder
    if folder.exists() and any(folder.iterdir()):
        parser.error("Use an empty evidence folder to preserve old captures.")
    folder.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        log=list(pool.map(lambda item:fetch(folder,item),sources))
    log.append(fetch(folder,("notice_sep_2026",sep_official,{})))
    (folder/"request_log.json").write_text(json.dumps(log,ensure_ascii=False,indent=2)+"\n","utf-8")
    for row in log:
        print(row["name"],row.get("http"),row.get("bytes"),row.get("error",""))


if __name__=="__main__":
    main()
