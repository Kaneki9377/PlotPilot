"""Effect of the quality-aware adjustment (proposal Sec. III.L).

For each dataset and its copy with injected errors, ranks the charts twice: with the adjustment (the
normal score) and without it (the score before the reliability factor and penalties). Counts the
misleading charts, meaning charts whose finding changes once the filled-in values are left out, among
the top 8 recommendations and on the dashboard, and how many charts carry a data note.

Usage:
    python scripts/evaluate_quality.py --out ../results/quality.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plotpilot.analysis import Context, analyze  # noqa: E402
from plotpilot.charts import rank, recommend  # noqa: E402
from plotpilot.cleaning import clean  # noqa: E402
from plotpilot.dashboard import choose_template, select, MAX_CHARTS, TARGET_CHARTS  # noqa: E402
from plotpilot.charts import TYPES  # noqa: E402
from plotpilot.evaluation import inject_errors  # noqa: E402
from plotpilot.loaders import read_table_path  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "datasets"
ADULT = ["age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation",
         "relationship", "race", "sex", "capital-gain", "capital-loss", "hours-per-week", "native-country", "income"]
FILES = ["epa.csv", "superstore.csv", "who.csv", "adult.csv"]


def picks(ctx, ranked):
    top = recommend(ctx, ranked, k=8)
    template = choose_template(ctx, ranked)
    sections = {TYPES[c["params"]["type"]][1] for c in ranked if c["score"] >= 0.3}
    dash = select(ctx, ranked, template, k=min(MAX_CHARTS, max(TARGET_CHARTS, len(sections) + 2)))
    return top, dash


def count(charts):
    return {"charts": len(charts),
            "misleading": sum(bool(c["quality"]["conclusion_changes"]) for c in charts),
            "with_note": sum(bool(c["quality"]["warnings"]) for c in charts)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", nargs="*", default=FILES)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--missing", type=float, default=0.05,
                    help="share of each numeric column removed in the corrupted copy (default 5%%, as in Update #2)")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = {}
    for f in a.files:
        raw = read_table_path(DATA / f, names=ADULT if f.endswith("adult.csv") else None).df
        corrupted = inject_errors(raw, rates={"missing": a.missing}, seed=a.seed).df
        for version, df in (("original", raw), ("corrupted", corrupted)):
            t0 = time.perf_counter()
            ctx = Context(clean(df, {}))
            analyze(ctx)
            ranked = rank(ctx)
            plain = sorted(({**c, "score": c["base"]} for c in ranked), key=lambda c: -c["score"])
            with_top, with_dash = picks(ctx, ranked)
            plain_top, plain_dash = picks(ctx, plain)
            res = {"candidates": len(ranked),
                   "candidates_misleading": sum(bool(c["quality"]["conclusion_changes"]) for c in ranked),
                   "candidates_lowered": sum(c["quality"]["factor"] < 0.999 for c in ranked),
                   "top8_with": count(with_top), "top8_without": count(plain_top),
                   "dashboard_with": count(with_dash), "dashboard_without": count(plain_dash),
                   "seconds": round(time.perf_counter() - t0, 2)}
            out.setdefault(f, {})[version] = res
            print(f"{f} {version}: {res['candidates_misleading']} of {res['candidates']} candidates misleading; "
                  f"top 8 misleading with/without adjustment {res['top8_with']['misleading']}/"
                  f"{res['top8_without']['misleading']}; dashboard {res['dashboard_with']['misleading']}/"
                  f"{res['dashboard_without']['misleading']}; dashboard charts with a note "
                  f"{res['dashboard_with']['with_note']} of {res['dashboard_with']['charts']}")
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
