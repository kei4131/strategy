"""Reproduce the explicitly paired probes against the preserved 6.4.2 entry points."""
import argparse
import hashlib
import json
from pathlib import Path

from ..ledger_foundation.investment import investment
from ..ledger_foundation.ledger import coverage
from ..ledger_foundation.run import normalized


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.cases.read_bytes()
    plan = json.loads(raw)
    methods = {"coverage":coverage, "investment":investment}
    results = []
    for case in plan["cases"]:
        probe = case.get("legacy")
        if probe is None:
            continue
        try:
            result = normalized(methods[probe["entry"]](**probe["input"]))
            record = {"returned":result}
        except (ValueError,KeyError,TypeError) as error:
            record = {"raised":type(error).__name__,"reason":str(error)}
        results.append({"id":case["id"],"old_entry":probe["entry"],**record})
        print(case["id"],record.get("reason",record.get("returned",{}).get("joint","returned accounting projection")))
    args.output.write_text(json.dumps({"implementation":plan["base"],
                                       "preregistered_sha256":hashlib.sha256(raw).hexdigest(),
                                       "cases":results},ensure_ascii=False,indent=2)+"\n",
                           encoding="utf-8",newline="\n")
    print(f"{len(results)} original-entry probes executed")


if __name__ == "__main__":
    main()
