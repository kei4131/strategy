"""Extract original ETF announcements, and compare them to unchanged Stage A inputs."""

from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
import json
import re

import pandas as pd

from .ledger import SHANGHAI, conservative_cash_open

NOTICE_NAMES={"notice_dec_2025":date(2025,12,26),"notice_sep_2026":date(2026,9,18)}
ISO_CN=r"(\d{4}年\d{1,2}月\d{1,2}日)"


def extract_date(text,pattern):
    found=re.search(pattern+ISO_CN,text)
    if not found:
        raise ValueError(f"Cannot find notice date after {pattern}")
    return datetime.strptime(found.group(1),"%Y年%m月%d日").date()


def extract_pdf(path):
    from pypdf import PdfReader
    content="".join(page.extract_text() for page in PdfReader(path).pages)
    text=re.sub(r"\s+","",content)
    if "基金主代码511010" not in text or "分红公告" not in text or "国泰基金管理有限公司" not in text:
        raise ValueError("PDF does not identify the expected fund and notice")
    match=re.search(r"本次分红方案[（(]单位[:：]元/10份基金份额[）)]([\d.]+)",text)
    if not match:
        raise ValueError("Could not verify the announced per-ten-shares amount")
    published=extract_date(text,r"公告送出日期[：:]?")
    record=extract_date(text,r"权益登记日")
    ex=extract_date(text,r"除息日")
    pay=extract_date(text,r"现金红利发放日")
    # The actual broker transfer date is only the expression ending in closed-market processing.
    settlement_match=re.search(ISO_CN+r"闭市后通过资金结算系统",text)
    if not settlement_match or "领取现金红利" not in text or "指定交易后" not in text:
        raise ValueError("Could not verify the announced broker transfer and designation terms")
    settlement=datetime.strptime(settlement_match.group(1),"%Y年%m月%d日").date()
    return published,record,ex,pay,Decimal(match.group(1))/10,settlement


def verify_notices(source_dir,stage_a,calendar):
    log=json.loads((source_dir/"request_log.json").read_text("utf-8"))
    requests={v["name"]:v for v in log}
    table=pd.read_csv(stage_a/"cash_action_checks.csv",dtype={"code":str}).query("code == '511010'").set_index("ex_date")
    opens=[datetime.combine(day.date(),time(9,30),SHANGHAI) for day in calendar]
    outputs=[]
    for name,expected_ex in NOTICE_NAMES.items():
        row=requests.get(name)
        if row is None or row.get("http")!=200 or not row.get("local_file","").endswith(".pdf"):
            outputs.append(dict(asset_id="511010",ex_date=expected_ex,source_id=name,verification_status="primary_file_unavailable"))
            continue
        path=source_dir/row["local_file"]
        digest=sha256(path.read_bytes()).hexdigest()
        if digest!=row["sha256"]:
            raise ValueError("Announcement digest does not match download")
        announced,record,ex,pay,unit,broker=extract_pdf(path)
        vendor=table.loc[str(expected_ex)]
        if (ex!=expected_ex or str(pay)!=vendor.pay_date or str(record)!=vendor.record_date or
                abs(unit-Decimal(str(vendor.per_old_share)))>Decimal("0.0000001") or not announced<=record<=ex<=broker<pay):
            raise ValueError("Issuer notice conflicts with the archived data or expected sequencing")
        booked=datetime.combine(pay,time(23,59,59),SHANGHAI)
        available=conservative_cash_open(booked,opens)
        outputs.append(dict(asset_id="511010",source_id=name,announcement_date=announced,announced_at=None,
            record_date=record,ex_date=ex,pay_date=pay,per_old_share=str(unit),
            intermediary_transfer_date=broker,intermediary_transfer_timing="after_close",
            exact_account_available_at=None,assumed_trade_available_at=available.isoformat() if available else None,
            designation_rule="claim_on_pay_date_if_designated_otherwise_second_trading_day_after_designation",
            verification_status="issuer_notice_primary_payment_terms_verified",
            clock_limit="No investor-level spendable timestamp in notice",
            source_url=row["url"],source_file=row["local_file"],source_sha256=digest,
            fetched_at=row["requested_at"]))
    return pd.DataFrame(outputs)
