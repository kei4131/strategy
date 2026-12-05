"""Bounded worker for public data requests; network results are kept as CSV/HTML."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def write_frame(frame, path):
    frame.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")


def fetch_calendar(destination):
    import akshare as ak
    from src.market_data import CALENDAR_NAME

    write_frame(ak.calendar_trade_date_hist_sina().rename(columns={"trade_date": "date"}),
                destination / CALENDAR_NAME)


def fetch_batch(first, last, destination):
    import akshare as ak
    from fetch_data import ETF_SYMBOLS, fund_actions

    key_dates = [d.replace("-", "") for d in (first, last)]
    feeds = {
        "399006.csv": lambda: ak.index_zh_daily_sina("sz399006"),
        "H30269.csv": lambda: ak.index_hist_csindex("H30269", *key_dates),
    }
    for code, symbol in ETF_SYMBOLS.items():
        feeds[f"etf_{code}_raw.csv"] = lambda symbol=symbol: ak.fund_etf_hist_sina(symbol)
        feeds[f"etf_{code}_actions.csv"] = lambda code=code: fund_actions(
            code, end_date=last, source_html=destination / f"etf_{code}_source.html",
        )

    def request(item):
        name, feed = item
        try:
            write_frame(feed(), destination / name)
        except Exception as exc:
            return f"{name} / {type(exc).__name__}: {exc}"
        return None

    with ThreadPoolExecutor(max_workers=len(feeds)) as pool:
        errors = [error for error in pool.map(request, feeds.items()) if error]
    if errors:
        raise RuntimeError("；".join(errors))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=["calendar", "batch"])
    cli.add_argument("destination", type=Path)
    cli.add_argument("--first")
    cli.add_argument("--last")
    args = cli.parse_args()
    if args.mode == "calendar":
        fetch_calendar(args.destination)
    else:
        fetch_batch(args.first, args.last, args.destination)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"{type(error).__name__}: {error}") from None
