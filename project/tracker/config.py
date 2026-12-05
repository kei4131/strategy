from datetime import time
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config import ROOT


SHANGHAI = ZoneInfo("Asia/Shanghai")
FINAL_BAR_AFTER = time(18, 0)
MAX_NEW_CLOSE_MOVE = 0.35
NETWORK_TIMEOUT_SECONDS = 75
STRATEGY_NAMES = {
    "rotation_75": "75/25 动态轮动",
    "rotation_100": "100% 动态轮动",
    "equal_hold": "50/50 静态组合",
    "growth_hold": "单持创业板",
    "dividend_hold": "单持红利低波",
}
STATE_LABELS = {"growth": "成长相对低位", "dividend": "红利相对低位", "none": "中性", "cash": "现金等待"}
SOURCE_NAMES = {
    "399006": "AKShare · 新浪指数日线",
    "H30269": "AKShare · 中证指数历史收盘",
    "159915": "AKShare · 新浪 ETF 未复权日线",
    "512890": "AKShare · 新浪 ETF 未复权日线",
    "交易日历": "AKShare · 新浪交易日历",
    "基金公司行动": "天天基金分红送配档案与已核实的基金公告",
}


def runtime_dir():
    return Path(os.environ.get("ROTATION_TRACKER_RUNTIME", ROOT / "runtime")).resolve()
