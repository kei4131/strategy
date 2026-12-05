from src.config import ROOT


SNAPSHOT_ID = "3695bc32381b4c9bbf4c0824208b2878"
CUTOFF = "2026-12-04"
FROZEN_DATA = ROOT / "runtime" / "snapshots" / SNAPSHOT_ID / "data"
OUTPUT_DIR = ROOT / "results_stage4"
WINDOWS = (750, 1000, 1250, 1500, 1750)
CONFIRMATIONS = (3, 5, 7, 10)
ALL_LOW = (.05, .10, .15)
ALL_HIGH = (.85, .90, .95)
RECENT_LOW = (.10, .15, .20)
RECENT_HIGH = (.80, .85, .90)
TILTS = (.50, .60, .75, .90, 1.0)
RANDOM_SEED = 20261204
RANDOM_DRAWS = 10_000
DATE_BUDGET_TOLERANCE = .05
PUBLICATION = {"399006": "2010-06-01", "399606": "2010-06-01", "H30269": "2013-12-19"}
SOURCE_LINKS = {
    "cni_method": "https://www.szse.cn/disclosure/notice/general/t20100531_500454.html",
    "csi_fact": "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/H30269factsheet.pdf",
    "split": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2021-10-25/512890_20211025_1_lJ5GeyLb.pdf",
    "growth_fund": "https://static.efunds.com.cn/html/fund/159915_fundinfo.htm",
    "dividend_fund": "https://www.sse.com.cn/assortment/fund/list/etfinfo/basic/index.shtml?FUNDID=512890",
}
