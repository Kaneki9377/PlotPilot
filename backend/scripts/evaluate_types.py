"""Type detection accuracy against hand labels (proposal Sec. III.L).

Reads evaluation/column_labels.csv (fill in the `label` column first; blank rows are skipped), runs
PlotPilot's type detection on each dataset and reports accuracy overall, per dataset, per type, a
confusion table and every mismatch.

Usage:
    python scripts/evaluate_types.py --labels ../evaluation/column_labels.csv --out ../results/types.json
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.loaders import read_table_path  # noqa: E402
from plotpilot.profiling import SEMANTIC_TYPES, profile_dataframe  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "datasets"
ADULT = ["age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
         "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week", "native-country", "income"]
ALIASES = {"number": "numeric", "date": "datetime", "time": "datetime", "category": "categorical",
           "place": "region", "id": "identifier", "lat": "latitude", "lon": "longitude", "lng": "longitude"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default=str(DATA.parent / "evaluation" / "column_labels.csv"))
    ap.add_argument("--out")
    a = ap.parse_args()
    lab = pd.read_csv(a.labels, dtype=str, keep_default_na=False)
    lab["label"] = lab["label"].str.strip().str.lower().replace(ALIASES)
    lab = lab[lab["label"] != ""]
    bad = sorted(set(lab["label"]) - set(SEMANTIC_TYPES))
    if bad:
        sys.exit(f"Unknown labels {bad}; use one of {SEMANTIC_TYPES}")
    rows = []
    for file, group in lab.groupby("file"):
        df = read_table_path(DATA / file, names=ADULT if file.endswith("adult.csv") else None).df
        detected = {p.name: p.semantic_type for p in profile_dataframe(df)[0]}
        for _, r in group.iterrows():
            rows.append({"dataset": r["dataset"], "column": r["column"], "label": r["label"],
                         "detected": detected.get(r["column"], "missing")})
    res = pd.DataFrame(rows)
    res["correct"] = res["label"] == res["detected"]
    out = {"columns": len(res), "accuracy": round(float(res["correct"].mean()), 3),
           "by_dataset": res.groupby("dataset")["correct"].agg(["mean", "size"]).round(3).to_dict("index"),
           "by_label": res.groupby("label")["correct"].agg(["mean", "size"]).round(3).to_dict("index"),
           "confusion": {f"{k[0]} -> {k[1]}": v for k, v in Counter(zip(res["label"], res["detected"])).items()
                         if k[0] != k[1]},
           "mismatches": res[~res["correct"]].to_dict("records")}
    print(f"{out['columns']} labeled columns, accuracy {out['accuracy']:.1%}")
    for d, v in out["by_dataset"].items():
        print(f"  {d}: {v['mean']:.1%} of {v['size']}")
    for m in out["mismatches"]:
        print(f"  mismatch: {m['dataset']} / {m['column']}: labeled {m['label']}, detected {m['detected']}")
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
