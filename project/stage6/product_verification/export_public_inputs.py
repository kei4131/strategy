"""Export just factual NAV and action fields for reproducible public review."""
import gzip
import json

from acquire import CODES, OUTPUT, ROOT, URLS, digest
import nav


def export():
    rows = []
    for key, url in URLS.items():
        path = OUTPUT / "raw" / f"{key}.gz"
        zipped = path.read_bytes()
        data = gzip.decompress(zipped)
        rows.append(dict(key=key, url=url, retrieved_Asia_Shanghai="2026-12-07",
                         local_cache_path=path.relative_to(ROOT).as_posix(),
                         raw_sha256=digest(data), gzip_sha256=digest(zipped), raw_bytes=len(data)))
    normalized = {}
    for code in CODES:
        holder = {}
        holder["manager_history"] = nav.official_series(code, nav.cached(code,"official_history"),"all")
        holder["manager_recent"] = nav.official_series(code, nav.cached(code,"official_recent"),"1y")
        holder["external_nav"], flags = nav.distributor_series(code, nav.cached(code,"eastmoney"))
        holder["external_flags"] = sorted(flags)
        holder["external_cash"] = nav.action_rows(nav.cached(code,"eastmoney_actions"))
        holder["manager_cash"], holder["manager_annual"] = nav.manager_tables(nav.cached(code,"official_page"),code)
        normalized[code] = holder
    nav.write_csv(OUTPUT / "public_inputs","archived_raw_sources.csv",rows)
    normalized_text = json.dumps(normalized,default=str,ensure_ascii=False,separators=(",",":"))
    (OUTPUT / "public_inputs/public_nav_facts.json.gz").write_bytes(gzip.compress(normalized_text.encode(),mtime=0))


if __name__ == "__main__":
    export()
