from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"
START_DATE = "2014-01-02"
END_DATE = "2026-12-01"
ETF_START = "2019-01-18"
HOLDOUT_START = "2023-01-01"
SESSIONS_PER_YEAR = 252
GROWTH_TILT_WEIGHT = 0.75
INDEX_CODES = {"growth": "399006", "dividend": "H30269"}
ETF_CODES = {"growth": "159915", "dividend": "512890"}
ETF_SUSPENSIONS = {"159915": ("2021-02-08",), "512890": ("2021-10-22",)}
CASH = "cash"
NO_SIGNAL = "none"


@dataclass(frozen=True)
class StrategyConfig:
    window: int = 1250
    confirmation_days: int = 5
    growth_all: float = 0.10
    growth_recent: float = 0.15
    dividend_all: float = 0.90
    dividend_recent: float = 0.85
    include_today: bool = False


@dataclass(frozen=True)
class ExecutionConfig:
    initial_capital: float = 100_000
    commission_bps: float = 3
    slippage_bps: float = 2

    @property
    def cost_rate(self):
        return (self.commission_bps + self.slippage_bps) / 10_000


STRATEGY = StrategyConfig()
EXECUTION = ExecutionConfig()
