import argparse
from pathlib import Path

from .audit import run


parser=argparse.ArgumentParser(description="5.4.1-B accounting-contract examples and data evidence only")
parser.add_argument("--output",type=Path,required=True)
parser.add_argument("--evidence",type=Path,required=True)
parser.add_argument("--original-a-replay",type=Path)
parser.add_argument("--checkpoint")
args=parser.parse_args()
if args.output.exists() and any(args.output.iterdir()):
    parser.error("Use an empty output directory.")
args.output.mkdir(parents=True,exist_ok=True)
run(args.output,args.evidence,args.original_a_replay,args.checkpoint)
