import numpy as np
import pandas as pd

if __package__:
    from .config import DATA_DIR, RESULTS_DIR, STRATEGY
else:
    from config import DATA_DIR, RESULTS_DIR, STRATEGY


def calculate_percentiles(data, window=STRATEGY.window, *, include_today=STRATEGY.include_today):
    """按行顺序比较比值，对并列值使用 <=。提供日期时校验时间顺序。"""
    if window < 1:
        raise ValueError("window must be positive")
    data = data.copy()
    if "date" in data:
        dates = pd.DatetimeIndex(pd.to_datetime(data["date"], errors="raise"))
        if dates.hasnans or dates.has_duplicates or not dates.is_monotonic_increasing:
            raise ValueError("date must be unique, valid and sorted")
    ratios = data["ratio"].to_numpy(dtype=float, na_value=np.nan)
    valid_history = np.empty(len(data), dtype=float)
    history_size = 0
    percentile_all = np.full(len(data), np.nan)
    percentile_5y = np.full(len(data), np.nan)
    for i, current in enumerate(ratios):
        if not np.isfinite(current) or current <= 0:
            continue
        valid_history[history_size] = current
        if include_today:
            history_size += 1
        if history_size:
            history = valid_history[:history_size]
            percentile_all[i] = np.mean(history <= current)
            if history_size >= window:
                percentile_5y[i] = np.mean(history[-window:] <= current)
        if not include_today:
            history_size += 1

    data["percentile_all"] = percentile_all
    data["percentile_5y"] = percentile_5y
    return data


def main():
    source = RESULTS_DIR / "merged.csv"
    if not source.exists():
        source = DATA_DIR / "merged.csv"
    data = calculate_percentiles(pd.read_csv(source))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    data.to_csv(RESULTS_DIR / "indicator.csv", index=False, encoding="utf-8-sig")
    print(data[["date", "ratio", "percentile_all", "percentile_5y"]].tail().to_string(index=False))


if __name__ == "__main__":
    main()
