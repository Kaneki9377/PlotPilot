"""Inject known errors into a dataset and save the corrupted file plus its answer key.

Usage:
    python scripts/inject_errors.py data/superstore.csv --out out/ [--seed 42] [--names a,b,c]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.evaluation import DEFAULT_RATES, inject_errors  # noqa: E402
from plotpilot.loaders import read_table_path  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--out", default="out")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--names", help="comma-separated column names for files without a header row")
    ap.add_argument("--rates", help=f"JSON overriding error rates, default {json.dumps(DEFAULT_RATES)}")
    a = ap.parse_args()
    names = a.names.split(",") if a.names else None
    raw = read_table_path(a.file, names=names).df
    inj = inject_errors(raw, json.loads(a.rates) if a.rates else None, seed=a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(a.file).stem
    inj.df.to_csv(out / f"{stem}_corrupted.csv", index=False)
    inj.key.assign(row=inj.key["row"] + 1).to_csv(out / f"{stem}_answer_key.csv", index=False)
    print(f"{len(inj.key)} errors injected:", inj.key["kind"].value_counts().to_dict())
    print(f"Saved {out / (stem + '_corrupted.csv')} and {out / (stem + '_answer_key.csv')}")


if __name__ == "__main__":
    main()
