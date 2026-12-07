"""Create the files for the Week 7 evaluation (proposal Sec. III.L) in the evaluation/ folder.

* column_labels.csv: every column of the test datasets with example values and an empty `label`
  column, for labeling semantic types by hand without seeing what PlotPilot detected.
* chart_choice_<dataset>.md and chart_choice_items.csv: for each dataset, every chart view PlotPilot
  can draw, described neutrally and in random order, so raters can pick the most useful ones without
  seeing PlotPilot's ranking. Only the list of possible charts is written, never the ranking.

Usage:
    python scripts/make_evaluation_kit.py --out ../evaluation
"""
import argparse
import json
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.analysis import Context, analyze  # noqa: E402
from plotpilot.charts import TYPES, _view_key, build, rank  # noqa: E402
from plotpilot.cleaning import clean  # noqa: E402
from plotpilot.loaders import read_table_path  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "datasets"
ADULT = ["age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
         "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week", "native-country", "income"]
# development datasets, then the two held back for an unbiased check
DATASETS = [("EPA", "epa.csv", None), ("Superstore", "superstore.csv", None), ("WHO", "who.csv", None),
            ("Census", "adult.csv", ADULT), ("Birdstrikes (held out)", "holdout/birdstrikes.csv", None),
            ("MPG (held out)", "holdout/mpg.csv", None)]


def load(file, names):
    return read_table_path(DATA / file, names=names).df


def view_text(spec: dict) -> str:
    label = TYPES[spec["type"]][0]
    sub = spec.get("subtitle") or ""
    return f"{label}: {sub}" if sub else label


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DATA.parent / "evaluation"))
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1. column labels (blind: PlotPilot's types are not written)
    rows = []
    for name, file, names in DATASETS:
        df = load(file, names)
        for col in df.columns:
            vals = df[col].astype(str).str.strip()
            vals = vals[vals != ""]
            examples = " | ".join(vals.drop_duplicates().head(5).tolist())
            rows.append({"dataset": name, "file": file, "column": col, "distinct_values": int(vals.nunique()),
                         "examples": examples[:160], "label": "", "notes": ""})
    pd.DataFrame(rows).to_csv(out / "column_labels.csv", index=False)
    print(f"column_labels.csv: {len(rows)} columns")

    # 2. chart choice packets
    items = []
    rng = random.Random(a.seed)
    for name, file, names in DATASETS:
        result = clean(load(file, names), {})
        ctx = Context(result)
        analyze(ctx)
        views, seen = [], set()
        for c in rank(ctx):
            key = json.dumps(_view_key(c["params"]), default=str)
            if key in seen:
                continue
            seen.add(key)
            spec = build(ctx, c["params"])
            views.append((key, view_text(spec), c["params"]))
        rng.shuffle(views)
        prefix = "".join(w[0] for w in name.split()[:1]).upper()
        lines = [f"# Chart choice: {name}", "",
                 f"File: `datasets/{file}` ({len(result.df):,} rows after cleaning). Columns: "
                 + ", ".join(f"`{c}`" for c in result.df.columns) + ".", "",
                 "Imagine you must present this dataset. Pick the **8 charts you would find most useful** "
                 "and write their IDs in `rater_choices.csv`. The list is in random order. Work on your own and "
                 "do not open PlotPilot's results for this dataset first.", "", "| ID | Chart |", "|---|---|"]
        for i, (key, text, params) in enumerate(views, 1):
            iid = f"{prefix}{i:02d}"
            lines.append(f"| {iid} | {text} |")
            items.append({"dataset": name, "item": iid, "chart": text, "view_key": key,
                          "params": json.dumps(params, default=str)})
        slug = file.split("/")[-1].replace(".csv", "")
        (out / f"chart_choice_{slug}.md").write_text("\n".join(lines) + "\n")
        print(f"chart_choice_{slug}.md: {len(views)} charts")
    pd.DataFrame(items).to_csv(out / "chart_choice_items.csv", index=False)


if __name__ == "__main__":
    main()
