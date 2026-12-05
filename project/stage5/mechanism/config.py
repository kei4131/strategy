from src.config import ROOT
from stage4.config import CUTOFF, FROZEN_DATA, PUBLICATION

SOURCE = ROOT / "results_stage4/source_data"
OUTPUT = ROOT / "results_stage5/mechanism"
SEED = 20261204
HORIZONS = (5, 20, 60, 120, 250, 500)
WINDOWS = (750, 1250, 1750)
STEP = 20
MIN_EVENTS = 20
BOOTSTRAP_REPS = 1999
FORMS = ("c", "ct")
ALPHAS = (0.01, 0.05, 0.10)
PERIODS = {
    "long_2010_joint": "2010-06-01",
    "joint_post_publication": PUBLICATION["H30269"],
    "joint_strategy_2014": "2014-01-02",
    "joint_etf_2019": "2019-01-18",
}
SOURCES = {
    "growth_price": ("cni_399006.csv", "399006", "国证指数"),
    "dividend_price": ("csi_H30269.csv", "H30269", "中证指数"),
    "growth_total": ("cni_399606.csv", "399606", "国证指数"),
    "dividend_total": ("csi_H20269.csv", "H20269", "中证指数"),
}
METHODOLOGY = {
    "growth": "https://www.cnindex.com.cn/docs/gz_399006.pdf",
    "dividend": "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/H30269factsheet.pdf",
    "growth_publication": "https://www.szse.cn/disclosure/notice/general/t20100531_500454.html",
    "cni_valuation": "https://www.cnindex.com.cn/module/index-detail.html?act_menu=1&indexCode=399006",
    "csi_valuation": "https://github.com/akfamily/akshare/blob/main/docs/data/index/index.md#index_value_csindex",
}
