"""Chart-selection hit rate (proposal Sec. III.L).

Raters pick the 8 most useful charts for each dataset from evaluation/chart_choice_<dataset>.md and
record them in evaluation/rater_choices.csv (columns: rater, dataset, item). PlotPilot's top 8 are the
first 8 charts of Recommend mode, compared as chart views (a line and an area chart of the same measure
count as the same view, as in the chart lists).

  hit rate          share of the raters' picks that are in PlotPilot's top 8, averaged over raters
  covered           share of PlotPilot's top 8 that at least one rater picked
  random baseline   expected hit rate if PlotPilot picked its charts at random from the list

Usage:
    python scripts/evaluate_charts.py --kit ../evaluation --out ../results/charts.json
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.analysis import Context, analyze  # noqa: E402
from plotpilot.charts import _view_key, rank, recommend  # noqa: E402
from plotpilot.cleaning import clean  # noqa: E402
from plotpilot.loaders import read_table_path  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "datasets"
ADULT = ["age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
         "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week", "native-country", "income"]
FILES = {"EPA": "epa.csv", "Superstore": "superstore.csv", "WHO": "who.csv", "Census": "adult.csv",
         "Birdstrikes (held out)": "holdout/birdstrikes.csv", "MPG (held out)": "holdout/mpg.csv"}


def top_views(file: str, k: int = 8) -> list[str]:
    df = read_table_path(DATA / file, names=ADULT if file.endswith("adult.csv") else None).df
    ctx = Context(clean(df, {}))
    analyze(ctx)
    views = []
    for c in recommend(ctx, rank(ctx), k=20):
        key = json.dumps(_view_key(c["params"]), default=str)
        if key not in views:
            views.append(key)
        if len(views) == k:
            break
    return views


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kit", default=str(DATA.parent / "evaluation"))
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--out")
    a = ap.parse_args()
    kit = Path(a.kit)
    items = pd.read_csv(kit / "chart_choice_items.csv", dtype=str)
    picks = pd.read_csv(kit / "rater_choices.csv", dtype=str, keep_default_na=False)
    picks = picks[picks["item"].str.strip() != ""]
    picks["item"] = picks["item"].str.strip().str.upper()
    key_of = dict(zip(items["item"], items["view_key"]))
    unknown = sorted(set(picks["item"]) - set(key_of))
    if unknown:
        sys.exit(f"Unknown item IDs in rater_choices.csv: {unknown}")
    out = {}
    for dataset, group in picks.groupby("dataset"):
        top = set(top_views(FILES[dataset], a.k))
        n_items = int((items["dataset"] == dataset).sum())
        per_rater = {}
        chosen_any = set()
        for rater, g in group.groupby("rater"):
            keys = [key_of[i] for i in g["item"]]
            chosen_any.update(keys)
            per_rater[rater] = round(sum(k in top for k in keys) / len(keys), 3)
        out[dataset] = {"raters": len(per_rater), "charts_listed": n_items,
                        "hit_rate": round(sum(per_rater.values()) / len(per_rater), 3),
                        "per_rater": per_rater,
                        "covered": round(len(top & chosen_any) / max(len(top), 1), 3),
                        "random_baseline": round(len(top) / max(n_items, 1), 3)}
        r = out[dataset]
        print(f"{dataset}: hit rate {r['hit_rate']:.0%} ({r['raters']} raters; random would be "
              f"{r['random_baseline']:.0%}), {r['covered']:.0%} of PlotPilot's top {a.k} picked by someone")
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
