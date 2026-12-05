import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import CASH, NO_SIGNAL, RESULTS_DIR, STRATEGY


def validate_signals(data, config=STRATEGY):
    dates = pd.to_datetime(data["date"])
    assert dates.notna().all() and dates.is_monotonic_increasing and dates.is_unique
    counts = data["candidate"].value_counts()
    actual = data[data["signal"] != NO_SIGNAL]
    assert not dates.loc[actual.index].dt.to_period("M").duplicated().any()
    assert not actual["signal"].eq(actual["signal"].shift()).any()
    assert data["ratio"].gt(0).all() and np.isfinite(data["ratio"]).all()

    ratios = data["ratio"].to_numpy()
    expected_global, expected_recent = [], []
    for i, ratio in enumerate(ratios):
        end = i + int(config.include_today)
        expected_global.append(np.count_nonzero(ratios[:end] <= ratio) / end if end else np.nan)
        expected_recent.append(
            np.count_nonzero(ratios[end - config.window:end] <= ratio) / config.window
            if end >= config.window else np.nan
        )
    np.testing.assert_allclose(data["percentile_all"], expected_global, equal_nan=True)
    np.testing.assert_allclose(data["percentile_5y"], expected_recent, equal_nan=True)

    confirmed = []
    directions = data["candidate"].tolist()
    for i, day in enumerate(data.itertuples(index=False)):
        direction = NO_SIGNAL
        if day.percentile_all <= config.growth_all and day.percentile_5y <= config.growth_recent:
            direction = "growth"
        if day.percentile_all >= config.dividend_all and day.percentile_5y >= config.dividend_recent:
            direction = "dividend"
        assert day.candidate == direction
        start = i - config.confirmation_days + 1
        confirmed.append(
            direction != NO_SIGNAL and start >= 0 and all(x == direction for x in directions[start:i + 1])
        )
    assert data["confirmed"].tolist() == confirmed

    current_target = CASH
    previous_signal_month = None
    for date, day in zip(dates, data.itertuples(index=False)):
        month = date.to_period("M")
        eligible = day.confirmed and day.candidate != current_target and month != previous_signal_month
        assert day.signal == (day.candidate if eligible else NO_SIGNAL)
        if eligible:
            previous_signal_month = month
            current_target = day.candidate
        assert day.target_on_close == current_target
    first_valid = dates.loc[data["percentile_5y"].notna()]
    return {
        "sessions": len(data),
        "recent_warmup_rows": int(data["percentile_5y"].isna().sum()),
        "recent_first_valid": str(first_valid.iloc[0].date()) if len(first_valid) else None,
        "candidate_counts": {key: int(counts.get(key, 0)) for key in (NO_SIGNAL, "growth", "dividend")},
        "confirmed_days": int(data["confirmed"].sum()),
        "signal_counts": {
            key: int(actual["signal"].eq(key).sum()) for key in ("growth", "dividend")
        },
        "signal_dates": dates.loc[actual.index].dt.strftime("%Y-%m-%d").tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description="Validate generated index signals")
    parser.add_argument("csv", type=Path, nargs="?", default=RESULTS_DIR / "signals.csv")
    args = parser.parse_args()
    result = validate_signals(pd.read_csv(args.csv))
    print("Validation passed", result)


if __name__ == "__main__":
    main()
