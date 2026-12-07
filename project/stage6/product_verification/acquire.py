"""Snapshot published NAV inputs without executing remote JavaScript."""
import argparse
import gzip
import hashlib
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "project/results_stage6/product_verification"
CODES = ("007364", "007365")
URLS = {
    f"{code}_{kind}": url.format(code=code)
    for code in CODES
    for kind, url in {
        "official_history": "https://cdn.efunds.com.cn/market/2.0/his/{code}_all.js",
        "official_recent": "https://cdn.efunds.com.cn/market/2.0/{code}_1y.js",
        "official_page": "https://www.efunds.com.cn/Mobile/fund/{code}.shtml",
        "eastmoney_actions": "https://fundf10.eastmoney.com/fhsp_{code}.html",
        "eastmoney": "https://fund.eastmoney.com/pingzhongdata/{code}.js",
    }.items()
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archive():
    cache = OUTPUT / "raw"
    cache.mkdir(parents=True, exist_ok=True)
    for key, url in URLS.items():
        path = cache / f"{key}.gz"
        if path.is_file():
            print(key, "cached", digest(gzip.decompress(path.read_bytes())))
            continue
        try:
            with urlopen(url, timeout=15) as response:
                data = response.read(3_000_001)
            if not data or len(data) > 3_000_000:
                raise ValueError("Unexpected public response length")
            path.write_bytes(gzip.compress(data, mtime=0))
            print(key, "downloaded", len(data), digest(data))
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            print(key, "unavailable", str(exc))
        time.sleep(0.35)
    return 0 if all((cache / f"{key}.gz").is_file() for key in URLS) else 1


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    raise SystemExit(archive())
