"""Summaries of the dashboard ratings and the System Usability Scale (proposal Sec. III.L).

dashboard_ratings.csv  rater, dataset, usefulness, readability, chart_types, coverage, kpi_readiness (1-5)
sus_responses.csv      participant, q1 ... q10 (1 = strongly disagree ... 5 = strongly agree)

SUS score (Brooke): odd items contribute (answer - 1), even items (5 - answer); the sum times 2.5 gives
0 to 100 per participant.

Usage:
    python scripts/summarize_ratings.py --kit ../evaluation --out ../results/ratings.json
"""
import argparse
import json
from pathlib import Path

import pandas as pd

CRITERIA = ["usefulness", "readability", "chart_types", "coverage", "kpi_readiness"]


def sus_score(row) -> float:
    total = 0
    for i in range(1, 11):
        v = int(row[f"q{i}"])
        if not 1 <= v <= 5:
            raise ValueError(f"q{i} must be 1-5, got {v}")
        total += (v - 1) if i % 2 else (5 - v)
    return total * 2.5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kit", default=str(Path(__file__).resolve().parents[2] / "evaluation"))
    ap.add_argument("--out")
    a = ap.parse_args()
    kit = Path(a.kit)
    out = {}
    d = kit / "dashboard_ratings.csv"
    if d.exists():
        r = pd.read_csv(d).dropna(subset=CRITERIA, how="all")
        if len(r):
            g = r.groupby("dataset")[CRITERIA].agg(["mean", "std", "count"]).round(2)
            out["dashboards"] = {ds: {c: {"mean": g.loc[ds, (c, "mean")], "sd": g.loc[ds, (c, "std")],
                                          "n": int(g.loc[ds, (c, "count")])} for c in CRITERIA} for ds in g.index}
            out["dashboards_overall"] = {c: round(float(r[c].mean()), 2) for c in CRITERIA}
            print("Dashboard ratings (mean of 1-5):")
            print(r.groupby("dataset")[CRITERIA].mean().round(2).to_string())
    s = kit / "sus_responses.csv"
    if s.exists():
        r = pd.read_csv(s).dropna(subset=[f"q{i}" for i in range(1, 11)])
        if len(r):
            scores = r.apply(sus_score, axis=1)
            out["sus"] = {"participants": int(len(scores)), "mean": round(float(scores.mean()), 1),
                          "sd": round(float(scores.std()), 1) if len(scores) > 1 else 0.0,
                          "min": float(scores.min()), "max": float(scores.max()),
                          "per_participant": dict(zip(r["participant"].astype(str), scores.round(1)))}
            print(f"SUS: mean {out['sus']['mean']} over {out['sus']['participants']} participants")
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2, default=float))


if __name__ == "__main__":
    main()
