import argparse
from pathlib import Path
from .audit import audit


parser=argparse.ArgumentParser(description="5.4.1 frozen-input and bond evidence audit only.")
parser.add_argument("--inputs",required=True,type=Path)
parser.add_argument("--output",required=True,type=Path)
args=parser.parse_args()
if args.output.exists() and any(args.output.iterdir()):
    parser.error("Use a new or empty audit output directory.")
audit(args.inputs,args.output)
print(f"Stage 5.4.1 data files audited and exported to {args.output.name}")
