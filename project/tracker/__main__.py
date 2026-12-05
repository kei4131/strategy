import argparse
import json

import pandas as pd

from .research import compute
from .store import Store
from .update import update


def main():
    cli = argparse.ArgumentParser(description="创业板与红利低波历史研究")
    cli.add_argument("command", choices=["update", "status"])
    cli.add_argument("--as-of", help="更新上限，格式 YYYY-MM-DD")
    args = cli.parse_args()
    store = Store()
    if args.command == "update":
        record = update(store, as_of=args.as_of)
        code = int(record["status"] in ("error", "busy"))
    else:
        snap = store.active()
        state = compute(snap).state
        record = {
            **{key: (None if pd.isna(value) else value) if not isinstance(value, (list, tuple)) else value
               for key, value in state.items()},
            "data_updated_at": snap.updated_at, "last_update": next(iter(store.logs()), None),
        }
        code = 0
    print(json.dumps(record, ensure_ascii=False, indent=2, default=str, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
