from dataclasses import dataclass

from src.config import ROOT
from stage4.config import CUTOFF, FROZEN_DATA


CAPITALS = (1000, 1498, 1500, 2000, 2500, 3000, 4000, 5000, 8000, 10000,
            15000, 20000, 30000, 50000, 100000)
MINIMUMS = (0, 1, 5)
COMMISSION_BPS = (1, 3, 5, 10)
ROUNDING = ("down", "min_error")
LOT = 100
MAX_ORDER = 1_000_000
ASSETS = ("159915", "512890")
STRATEGIES = {"rotation_75": "75/25 轮动", "rotation_100": "100% 轮动",
              "growth_hold": "单持创业板", "dividend_hold": "单持红利低波",
              "equal_hold": "50/50 静态"}
ROTATIONS = ("rotation_75", "rotation_100")
FROZEN_MANIFEST = ROOT / "results_stage4" / "frozen_baseline.json"
OUTPUT = ROOT / "results_stage5" / "capital"
SOURCE_URLS = {
    "sse": "https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml",
    "odd": "https://big5.sse.com.cn/site/cht/www.sse.com.cn/lawandrules/guide2025/stock/jyglywznylc/tz/c/c_20140701_10798026.shtml",
    "szse": "https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html",
    "szse_history": "https://investor.szse.cn/disclosure/notice/t20060515_499577.html",
    "szse_etf": "https://investor.szse.cn/warning/activities/fundIntroduction/t20210104_584079.html",
    "split": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2021-10-25/512890_20211025_1_lJ5GeyLb.pdf",
}


@dataclass(frozen=True)
class Fees:
    minimum: float = 0
    commission_bps: float = 3
    slippage_bps: float = 2

    def __post_init__(self):
        if min(self.minimum, self.commission_bps, self.slippage_bps) < 0 or self.rate >= 1:
            raise ValueError("Invalid simulated fees")

    @property
    def commission_rate(self):
        return self.commission_bps / 10_000

    @property
    def slippage_rate(self):
        return self.slippage_bps / 10_000

    @property
    def rate(self):
        return self.commission_rate + self.slippage_rate


BASE_FEES = Fees()
HIGH_FEES = Fees(0, 65, 2)
