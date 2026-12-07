"""Compare publisher and distributor NAVs and audit total-return reconstruction."""
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
import gzip
from html import unescape
import json
import re

from acquire import CODES, OUTPUT, ROOT

START, CUTOFF = "2019-12-03", "2026-12-04"
OPEN = "2019-12-24"
CN = timezone(timedelta(hours=8))
PUBLIC = OUTPUT / "public_inputs"
ANNEX = ROOT / "project/results_stage6/asset_research_b2/raw"
CALENDAR = ROOT / "project/runtime/snapshots/3695bc32381b4c9bbf4c0824208b2878/data/trading_calendar_sina.csv"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src))


def write_csv(directory, filename, rows):
    if not rows:
        raise ValueError(f"No evidence rows for {filename}")
    with (directory / filename).open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=tuple(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def cached(code, role):
    path = OUTPUT / "raw" / f"{code}_{role}.gz"
    return gzip.decompress(path.read_bytes()).decode("utf-8-sig")


def push_unique(rows, day, value):
    if day in rows:
        raise ValueError(f"Duplicate observations: {day}")
    if not START <= day <= CUTOFF:
        return
    rows[day] = value


def amt(value):
    output = D(value)
    if not output.is_finite() or output <= 0:
        raise ValueError(f"Invalid NAV or cash action: {value}")
    return output


def official_series(code, source, role):
    match = re.fullmatch(fr'\s*mk_{code}_{role}="([^"]+)";\s*', source)
    if not match:
        raise ValueError(f"Manager response does not identify {code}/{role}")
    records = {}
    previous = ""
    for row in match[1].split(";")[1:]:
        if not row:
            continue
        raw_day, perf, unit, cumulative, _ = row.split("_")
        day = datetime.strptime(raw_day, "%Y%m%d").date().isoformat()
        if day <= previous:
            raise ValueError(f"Unsorted official rows for {code}: {day}")
        previous = day
        push_unique(records, day, (amt(unit), amt(cumulative), D(perf)))
    return records


def distributor_series(code, source):
    if not re.search(fr'\bfS_code\s*=\s*"{code}"', source):
        raise ValueError("Wrong distributor share class")
    def array(name):
        index = re.search(fr'\b{name}\s*=\s*', source).end()
        return json.JSONDecoder(parse_float=D).raw_decode(source[index:])[0]
    def cn_date(timestamp):
        return datetime.fromtimestamp(timestamp / 1000, CN).date().isoformat()
    units, cumulatives, flags = {}, {}, set()
    for item in array("Data_netWorthTrend"):
        day = cn_date(item["x"])
        push_unique(units, day, amt(item["y"]))
        if item["unitMoney"] and START <= day <= CUTOFF:
            if not item["unitMoney"].startswith("分红"):
                raise ValueError(f"Unexpected share action: {code} {day} {item['unitMoney']}")
            flags.add(day)
    for timestamp, value in array("Data_ACWorthTrend"):
        push_unique(cumulatives, cn_date(timestamp), amt(value))
    if units.keys() != cumulatives.keys() or list(units) != sorted(units):
        raise ValueError(f"Inconsistent distributor NAV dates for {code}")
    return {day: (v, cumulatives[day]) for day, v in units.items()}, flags


def action_rows(source):
    found = {}
    for record, ex_date, cash, paid in re.findall(
        r"<td>(\d{4}-\d\d-\d\d)</td><td>(\d{4}-\d\d-\d\d)</td>"
        r"<td>每10份派现金([\d.]+)元</td><td>(\d{4}-\d\d-\d\d)</td>",
        source,
    ):
        push_unique(found, ex_date, (amt(cash) / 10, record, paid))
    if not found:
        raise ValueError("No published distributor cash actions")
    if not re.search(r'(?:暂无[^<]{0,36}拆分|暂无[^<]{0,36}折算|暂无[^<]{0,36}数据)', source.split("拆分折算")[-1]):
        raise ValueError("Verify distributor split table before using cash-only reconstruction")
    return found


def manager_tables(source, code):
    def slice_table(marker):
        return source.split(marker, 1)[1].split("</table>", 1)[0]
    actions = {}
    for match in re.finditer(r"<tr\b[^>]*>(.*?)</tr>", slice_table("每份红利(元)"), flags=re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", match[1], re.S)
        if len(cells) != 4:
            continue
        record, base, amount, paid = [unescape(re.sub(r"<[^>]+>", "", cell)).strip() for cell in cells]
        if re.fullmatch(r"\d{4}-\d\d-\d\d", record):
            push_unique(actions, record, (amt(amount), base, paid))
    annual = {}
    pattern = fr">\s*(20\d{{2}})\s*</div>(?:(?!>\s*20\d{{2}}\s*</div>).)*?\.fund-{code}-\d+','([-\.\d]+)%'"
    for year, value in re.findall(pattern, slice_table("报告期间"), flags=re.S):
        annual[int(year)] = D(value) / 100
    return actions, annual


def return_level(rows, dividends):
    if not set(dividends) <= rows.keys():
        raise ValueError("Unmatched ex-date in NAV observations")
    prior = None
    index = D(1)
    out = {}
    for day, (unit, _) in rows.items():
        if prior is not None:
            index *= (unit + dividends.get(day, 0)) / prior
        out[day] = index
        prior = unit
    return out


def input_facts():
    payload = json.loads(gzip.decompress((PUBLIC / "public_nav_facts.json.gz").read_bytes()))
    if set(payload) != set(CODES):
        raise ValueError("Unexpected public market-data class set")
    parsed = {}
    for code, inputs in payload.items():
        def numbers(field, decimal_columns):
            return {
                day: tuple(D(v) if col < decimal_columns else v for col, v in enumerate(values))
                for day, values in inputs[field].items()
            }
        parsed[code] = (
            numbers("manager_history", 3), numbers("manager_recent", 3), numbers("external_nav", 2),
            set(inputs["external_flags"]), numbers("external_cash", 1), numbers("manager_cash", 1),
            {int(year): D(v) for year, v in inputs["manager_annual"].items()},
        )
    return parsed


def analyse(output):
    calendar = {r["date"] for r in read_csv(CALENDAR) if START <= r["date"] <= CUTOFF}
    summaries, daily, actions, years, gaps, diagnostics = [], [], [], [], [], []
    levels = {}
    for code, (old, recent, external, flags, cash, ma, annual) in input_facts().items():
        overlap = old.keys() & recent.keys()
        official_conflicts = sum(old[d] != recent[d] for d in overlap)
        official = dict(sorted((old | recent).items()))
        if not ma or not annual or flags != cash.keys() or not ma.keys() <= cash.keys():
            raise ValueError(f"Unmatched actions or missing source audit for {code}")
        if any(ma[d][0] != cash[d][0] or ma[d][2] != cash[d][2] for d in ma):
            raise ValueError(f"Manager cash or pay-date differs for {code}")
        if official_conflicts:
            raise ValueError(f"Manager archive/recent source conflict for {code}")
        if code == "007364":
            prior = {r["date"]: D(r["value"]) for r in read_csv(ANNEX / f"{code}_unit.csv")}
            diagnostics.append(dict(code=code, metric="legacy_unit_matched_dates",
                                    value=sum(external[d][0] == prior[d] for d in external.keys() & prior.keys())))
            diagnostics.append(dict(code=code, metric="legacy_unit_comparable_dates",
                                    value=len(external.keys() & prior.keys())))
            prior_cum = {r["date"]: D(r["value"]) for r in read_csv(ANNEX / f"{code}_cum.csv")}
            prior_actions = {r["ex_date"]: D(re.search(r"([\d.]+)元", r["distribution_per_10"])[1]) / 10
                             for r in read_csv(ANNEX / f"{code}_distribution.csv")}
            for label, prior_values, candidate in [
                ("legacy_cumulative", prior_cum, {d: v[1] for d, v in external.items()}),
                ("legacy_cash_events", prior_actions, {d: v[0] for d, v in cash.items()}),
            ]:
                comparable = prior_values.keys() & candidate.keys()
                diagnostics.append(dict(code=code, metric=label + "_matched_dates",
                                        value=sum(prior_values[d] == candidate[d] for d in comparable)))
                diagnostics.append(dict(code=code, metric=label + "_comparable_dates", value=len(comparable)))
        common = external.keys() & official.keys()
        for day in sorted((calendar - common) | ((external.keys() | official.keys()) - calendar) | (external.keys() ^ official.keys())):
            gaps.append(dict(code=code, date=day, exchange_reference=day in calendar, issuer=day in official,
                             distributor=day in external, added_by_interpolation=False,
                             note="contract inception: third-party baseline" if day == START else "issuer/distributor point outside reference calendar" if day not in calendar else "pre-open day; published NAV not observed" if day < OPEN else "open period; investigate missing record"))
        index = return_level(external, {d: a[0] for d, a in cash.items()})
        levels[code] = index
        gap_deltas = []
        for day in external:
            on = official.get(day)
            unit, cumulative = external[day]
            daily.append(dict(code=code, date=day, unit_nav=unit, cumulative_nav=cumulative,
                              publisher_unit_nav=on[0] if on else None, publisher_cum_nav=on[1] if on else None,
                              cash_ex=cash.get(day, (D(0),))[0], reinvested_index=index[day],
                              manager_reported_index=1 + on[2] if on else None,
                              scope="dual_public_points" if on else "distributor_only"))
            if on:
                gap_deltas.append(abs(index[day] - 1 - on[2]))
        for day, (amount, record, pay) in sorted(cash.items()):
            previous = max(d for d in external if d < day)
            actions.append(dict(code=code, record_date=record, ex_date=day, paid_date=pay, cash_per_pre_action_share=amount,
                                manager_dashboard_record_date=day if day in ma else None,
                                manager_pay_date=ma[day][2] if day in ma else None, distributor_chart_flag=day in flags,
                                evidence="manager_and_distributor_cash" if day in ma else "distributor_amount_manager_return_crosscheck",
                                nav_raw_change=external[day][0] / external[previous][0] - 1,
                                economic_return=index[day] / index[previous] - 1))
        biggest = max(abs(b / a - 1) for a, b in zip(index.values(), list(index.values())[1:]))
        for year, expected in sorted(annual.items()):
            start = max(d for d in index if d < f"{year}-01-01")
            end = max(d for d in index if d < f"{year + 1}-01-01")
            rebuilt = index[end] / index[start] - 1
            years.append(dict(code=code, year=year, start=start, end=end, rebuilt=rebuilt, manager_report=expected,
                              difference=rebuilt-expected, absolute_tolerance=D(".00015"),
                              within_tolerance=abs(rebuilt-expected) <= D(".00015")))
        summaries.append(dict(code=code, start=min(external), end=max(external), distributor_dates=len(external),
                              manager_dates=len(official), paired_dates=len(common), both_nav_values_match=sum(
                                  external[d] == official[d][:2] for d in common),
                              manager_overlap=len(overlap), manager_overlap_conflicts=official_conflicts,
                              exchange_reference_count=len(calendar), distributor_on_reference=len(calendar & external.keys()),
                              manager_on_reference=len(calendar & official.keys()), distributor_off_reference=len(external.keys()-calendar),
                              first_year_reference_missing=sum(d < "2020" and d not in external for d in calendar),
                              after_2019_reference_missing=sum(d >= "2020" and d not in external for d in calendar),
                              open_reference_count=sum(d >= OPEN for d in calendar),
                              open_reference_missing=sum(d >= OPEN and d not in common for d in calendar),
                              corporate_cash_events=len(cash), independently_listed_cash_events=len(ma),
                              abs_daily_or_bridged_return_max=biggest,
                              max_abs_rebuilt_index_vs_manager=max(gap_deltas),
                              full_return=index[max(index)]-1, evidence="distinct publisher/distributor; original upstream manager; no publication timestamps"))
    for begin, end in ((START, CUTOFF), ("2019-12-31", "2022-12-30"), ("2022-12-30", "2025-12-31"), ("2025-12-31", CUTOFF)):
        both = levels["007364"].keys() & levels["007365"].keys()
        dates = sorted(d for d in both if begin <= d <= end)
        start, stop = dates[0], dates[-1]
        a, c = (levels[x][stop] / levels[x][start] - 1 for x in CODES)
        diagnostics.append(dict(code="A-C", metric=f"{start} to {stop}; {len(dates)} paired NAV dates",
                                value=f"A={a:.8f}; C={c:.8f}; A_minus_C={a-c:.8f}"))
    for name, rows in (("nav_audit", summaries), ("nav_daily", daily), ("cash_actions", actions),
                       ("official_annual_comparison", years), ("nav_coverage_exceptions", gaps), ("nav_diagnostics", diagnostics)):
        write_csv(output, f"{name}.csv", rows)
    return summaries
