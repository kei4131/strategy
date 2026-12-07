"""Reproduce 6.3.6-A from archived, versioned inputs."""
import argparse
import json
from pathlib import Path
import platform
import shutil

from acquire import OUTPUT, ROOT, digest
import contracts
import fees
import nav

BASELINE = ROOT / "project/results_stage4/frozen_baseline.json"
PREREG = ROOT / "06-第六阶段/6.3.6-A/预登记.md"
CHECKPOINT = "de782b96d69fe4da316ab863a97de23d2e4e81bb"


def freeze(output):
    manifest = json.loads(BASELINE.read_text(encoding="utf-8"))
    data = ROOT / "project/runtime/snapshots" / manifest["snapshot_id"] / "data"
    files = [(data / k, v) for k,v in manifest["frozen_input_files"].items()]
    files += [(ROOT / "project" / k, v) for field in ("code_files_sha256", "stage4_files_sha256")
              for k, v in manifest[field].items()]
    check = []
    for path, expected in files:
        actual = digest(path.read_bytes()) if path.is_file() else None
        check.append(dict(path=path.relative_to(ROOT).as_posix(), expected=expected, actual=actual, match=actual==expected))
    nav.write_csv(output,"frozen_verification.csv",check)
    if len(check)!=27 or not all(x["match"] for x in check):
        raise ValueError("Protected files differ from the frozen manifest")
    return len(check)


def main(output):
    output.mkdir(parents=True,exist_ok=True)
    protected = freeze(output)
    assets, clocks = contracts.analyse(output)
    result = nav.analyse(output)
    sizes = fees.analyse(output)
    shutil.copyfile(nav.PUBLIC / "archived_raw_sources.csv", output / "archived_raw_sources.csv")
    files = [BASELINE,PREREG,PREREG.with_name("政金债现行招募条款核验.md"), fees.ROUTES, fees.QUOTES, fees.TERMS, contracts.BASE_SOURCES, nav.CALENDAR]
    files += [nav.ANNEX / f"007364_{s}.csv" for s in ("unit","cum","distribution")]
    files += sorted(Path(__file__).parent.glob("*.py"))
    files += sorted(nav.PUBLIC.glob("*"))
    inputs = {path.relative_to(ROOT).as_posix():digest(path.read_bytes()) for path in files}
    outputs = {p.name:digest(p.read_bytes()) for p in sorted(output.glob("*.csv"))}
    spec = dict(experiment="6.3.6-A", checkpoint=CHECKPOINT, research_date_Asia_Shanghai="2026-12-07",
                history_cutoff_Asia_Shanghai=nav.CUTOFF, software=platform.python_version(),
                dependencies="Python standard library", raw_bytes_see="archived_raw_sources.csv",
                inputs=inputs, output_sha256=outputs, frozen_files_matched=protected, records={
                    "product_cards":assets, "execution_contract":clocks, "nav":[x["paired_dates"] for x in result],
                    "stage_product_matrix":sizes[0], "additional_cash":sizes[1], "correction_gap":sizes[2],
                    "fund_fee_cycles":sizes[3],"share_class_comparison":sizes[4]})
    (output/"manifest.json").write_text(json.dumps(spec,indent=2,ensure_ascii=False)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps(spec["records"],ensure_ascii=False))
    print("frozen files:",protected,"deterministic CSV files:",len(outputs),"Python:",platform.python_version())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUTPUT)
    main(parser.parse_args().output)
