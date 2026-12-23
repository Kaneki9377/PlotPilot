"""Evaluate PlotPilot's cleaning on datasets with injected errors.

For each dataset: inject known errors, clean the corrupted table, and score
every error type against the answer key. Also compares fill methods on the
values that were removed.

Usage:
    python scripts/evaluate_cleaning.py --data ../datasets --out results/
Expects any of: adult.csv (no header), superstore.csv, who.csv, epa.csv
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.evaluation import evaluate, fill_comparison, inject_errors  # noqa: E402
from plotpilot.loaders import read_table_path  # noqa: E402

ADULT_NAMES = ["age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
               "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week",
               "native-country", "income"]
DATASETS = {"epa.csv": None, "superstore.csv": None, "who.csv": None, "adult.csv": ADULT_NAMES}
HOLDOUT = {"holdout/birdstrikes.csv": None, "holdout/mpg.csv": None}   # run once, after the rules are final


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="datasets")
    ap.add_argument("--out", default="results")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--only", help="comma-separated file names to evaluate (default: all)")
    ap.add_argument("--no-knn", action="store_true", help="skip the slow KNN comparison")
    ap.add_argument("--holdout", action="store_true", help="evaluate the held-out datasets instead")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    all_results = {}
    only = set(a.only.split(",")) if a.only else None
    name = "evaluation_holdout.json" if a.holdout else "evaluation.json"
    previous = out / name
    if only and previous.exists():
        all_results = json.loads(previous.read_text())
    for fname, names in (HOLDOUT if a.holdout else DATASETS).items():
        if only and fname not in only:
            continue
        path = Path(a.data) / fname
        if not path.exists():
            print(f"skip {fname} (not found)")
            continue
        t0 = time.time()
        raw = read_table_path(path, names=names).df
        inj = inject_errors(raw, seed=a.seed)
        res = evaluate(raw, inj, {"today": "2026-11-15"})
        ts = res["time_series"]["is_time_series"]
        methods = ["auto", "median", "mean", "group_median"] + ([] if a.no_knn else ["knn"]) + \
            (["interpolate", "ffill"] if ts else [])
        res["fill_comparison"] = fill_comparison(inj, methods, {"today": "2026-11-15"})
        res["rows"], res["columns"] = int(raw.shape[0]), int(raw.shape[1])
        res["seconds"] = round(time.time() - t0, 1)
        all_results[fname] = res
        print(f"\n== {fname} ({raw.shape[0]} rows, {res['seconds']}s, time series: {ts})")
        for k, v in res["metrics"].items():
            print(f"  {k:12s} {v}")
        print("  fill methods:", res["fill_comparison"])
    (out / name).write_text(json.dumps(all_results, indent=2, default=str))
    print(f"\nSaved {out / name}")


if __name__ == "__main__":
    main()
