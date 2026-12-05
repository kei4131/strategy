import pandas as pd

if __package__:
    from .config import CASH, NO_SIGNAL, RESULTS_DIR, STRATEGY
else:
    from config import CASH, NO_SIGNAL, RESULTS_DIR, STRATEGY


def mark_candidates(data, config=STRATEGY, *, include_streak=False):
    """在完整的指数日线上计算候选方向和连续确认。"""
    if config.confirmation_days < 1:
        raise ValueError("confirmation_days must be positive")
    if not (
        0 <= config.growth_all < config.dividend_all <= 1
        and 0 <= config.growth_recent < config.dividend_recent <= 1
    ):
        raise ValueError("growth and dividend thresholds must be distinct and ordered")
    data = data.copy()
    dates = pd.DatetimeIndex(pd.to_datetime(data["date"], errors="raise"))
    if dates.hasnans or dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("date must be unique, valid and sorted")
    data["date"] = dates
    data["candidate"] = NO_SIGNAL
    growth = (
        (data["percentile_all"] <= config.growth_all)
        & (data["percentile_5y"] <= config.growth_recent)
    )
    dividend = (
        (data["percentile_all"] >= config.dividend_all)
        & (data["percentile_5y"] >= config.dividend_recent)
    )
    data.loc[growth, "candidate"] = "growth"
    data.loc[dividend, "candidate"] = "dividend"
    direction = data["candidate"]
    run_id = direction.ne(direction.shift()).cumsum()
    consecutive = direction.groupby(run_id).cumcount() + 1
    data["confirmed"] = (direction != NO_SIGNAL) & (consecutive >= config.confirmation_days)
    if include_streak:
        data["streak_days"] = consecutive.where(direction.ne(NO_SIGNAL), 0)
    return data


def select_signals(data, *, check_execution_month=False, following_session=None):
    """用已确认候选方向维护目标仓位。ETF 模拟额外限制实际成交月。"""
    data = data.copy()
    accepted = []
    targets = []
    execution_dates = []
    dates = pd.DatetimeIndex(data["date"])
    execution_calendar = pd.Series(dates)
    if check_execution_month:
        execution_calendar = execution_calendar.where(data["tradable"].to_numpy())
    if following_session is not None:
        following_session = pd.Timestamp(following_session)
        if dates.empty or following_session <= dates[-1]:
            raise ValueError("Following session must be after the last observed date")
        execution_calendar.loc[len(dates)] = following_session
    next_dates = execution_calendar.bfill().shift(-1).iloc[:len(dates)]
    signal_months = set()
    execution_months = set()
    target = CASH
    pending_until = pd.NaT
    for date, next_date, direction, confirmed in zip(
        dates, next_dates, data["candidate"], data["confirmed"]
    ):
        month = date.to_period("M")
        execution_month = next_date.to_period("M") if pd.notna(next_date) else None
        signal = NO_SIGNAL
        if (
            confirmed
            and direction != target
            and month not in signal_months
            and (pd.isna(pending_until) or date >= pending_until)
            and (not check_execution_month or execution_month not in execution_months)
        ):
            signal = target = direction
            signal_months.add(month)
            if execution_month is not None:
                execution_months.add(execution_month)
            pending_until = next_date
        accepted.append(signal)
        targets.append(target)
        execution_dates.append(next_date if signal != NO_SIGNAL else pd.NaT)
    data["signal"] = accepted
    data["target_on_close"] = targets
    data["planned_execution_date"] = pd.to_datetime(execution_dates)
    return data


def generate_signals(data, config=STRATEGY):
    return select_signals(mark_candidates(data, config))


def main():
    data = generate_signals(pd.read_csv(RESULTS_DIR / "indicator.csv"))
    data.to_csv(RESULTS_DIR / "signals.csv", index=False, encoding="utf-8-sig")
    print(data.loc[data["signal"] != NO_SIGNAL, ["date", "signal"]].to_string(index=False))


if __name__ == "__main__":
    main()
