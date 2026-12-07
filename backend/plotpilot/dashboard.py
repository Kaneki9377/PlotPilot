"""Stage 6: dashboard assembly.

Picks four to eight charts from the ranked candidates, adds KPI cards, and arranges them in
one of four layout templates chosen from the data (time-focused, geographic, category-focused,
general overview). Charts are grouped into labeled sections with the most important content
first. A diversity rule makes the dashboard cover different kinds of insight and stops one
column from dominating.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .analysis import (Context, lab, measure_importance, nice, period_label, summary_stats, trend_numbers,
                       with_agg)
from .charts import TYPES, _ins, build, colors_for

TEMPLATES = {
    "time": {"label": "Time-focused", "order": ["trends", "comparisons", "distributions", "relationships", "locations"]},
    "geo": {"label": "Geographic", "order": ["locations", "comparisons", "trends", "distributions", "relationships"]},
    "category": {"label": "Category-focused", "order": ["comparisons", "distributions", "trends", "relationships", "locations"]},
    "overview": {"label": "General overview", "order": ["comparisons", "trends", "relationships", "distributions", "locations"]},
}
SECTION_TITLES = {"trends": "Trends", "comparisons": "Comparisons", "distributions": "Distributions",
                  "relationships": "Relationships", "locations": "Locations"}
MIN_CHARTS, TARGET_CHARTS, MAX_CHARTS = 4, 6, 8


def choose_template(ctx: Context, ranked: list[dict]) -> str:
    best = {}
    for c in ranked:
        sec = TYPES[c["params"]["type"]][1]
        best[sec] = max(best.get(sec, 0), c["score"])
    if best.get("trends", 0) >= 0.55 and ctx.time:
        return "time"
    if best.get("locations", 0) >= 0.6 and best.get("locations", 0) >= best.get("comparisons", 0):
        return "geo"
    if best.get("comparisons", 0) >= 0.5:
        return "category"
    return "overview"


def select(ctx: Context, ranked: list[dict], template: str, k: int = TARGET_CHARTS) -> list[dict]:
    """Greedy pick with a diversity rule: every kind of section first, no column in more than
    three charts, no two charts showing the same view."""
    from .charts import _same_view
    order = TEMPLATES[template]["order"]
    picked, per_col = [], {}
    sections_with_charts = {TYPES[c["params"]["type"]][1] for c in ranked if c["score"] >= 0.3}
    per_section = 2 if len(sections_with_charts) >= 4 else 3

    def ok(c, col_limit=3, fallback=False):
        if c.get("fallback") and not fallback:
            return False   # same finding as a map; only to reach the minimum number of charts
        p = c["params"]
        cols = [v for v in (p.get("x"), p.get("y"), p.get("color"), p.get("parent")) if v]
        if any(per_col.get(col, 0) >= col_limit for col in cols):
            return False
        if sum(1 for q in picked if q["params"]["type"] == p["type"]) >= 2:
            return False
        sec = TYPES[p["type"]][1]
        if sum(1 for q in picked if TYPES[q["params"]["type"]][1] == sec) >= per_section:
            return False
        return not any(_same_view(p, q["params"]) for q in picked)

    def take(c):
        picked.append(c)
        p = c["params"]
        for col in [v for v in (p.get("x"), p.get("y"), p.get("color"), p.get("parent")) if v]:
            per_col[col] = per_col.get(col, 0) + 1

    # one per section, in the template's order, if the section has a reasonable chart
    for sec in order:
        for c in ranked:
            if TYPES[c["params"]["type"]][1] == sec and c["score"] >= 0.3 and ok(c):
                take(c)
                break
    # then the best remaining charts; comparisons and trends carry more insights than a second histogram
    weight = {"trends": 1.0, "comparisons": 1.0, "locations": 1.0, "relationships": 0.9, "distributions": 0.85}
    rest = sorted((c for c in ranked if c not in picked and c["score"] >= 0.25),
                  key=lambda c: -c["score"] * weight[TYPES[c["params"]["type"]][1]])
    for c in rest:
        if len(picked) >= k:
            break
        if ok(c):
            take(c)
    if len(picked) < MIN_CHARTS:
        # a narrow table (one measure) cannot fill four charts without using a column more than three times
        # or showing a map's finding again as a bar chart
        for limit, fallback in ((3, False), (4, False), (4, True)):
            for c in ranked:
                if len(picked) >= MIN_CHARTS:
                    break
                if c not in picked and ok(c, limit, fallback):
                    take(c)
    return picked[:MAX_CHARTS]


FLAG_CATEGORIES = ("outliers", "invalid", "cross_column")


def flag_effect(ctx: Context, m: str, agg: str) -> str | None:
    """How much the flagged values of a measure change its KPI total or average, when that is 5% or more.
    Flagged values are kept by default (a flag is only a question), so the card says when they matter."""
    if ctx.excluded or not len(ctx.flags):
        return None
    fl = ctx.flags[(ctx.flags["column"] == m) & ctx.flags["category"].isin(FLAG_CATEGORIES)]
    rows = ctx.df.index.intersection(pd.Index(fl["row"].unique()))
    v = ctx.df[m]
    if not len(rows) or v.loc[rows].notna().sum() == 0:
        return None
    w = ctx.w if ctx.w is not None else pd.Series(1.0, index=v.index)
    ok = v.notna() & w.notna()
    keep = ok & ~v.index.isin(rows)

    def value(mask):
        if agg == "sum":
            return float((v[mask] * w[mask]).sum())
        return float((v[mask] * w[mask]).sum() / w[mask].sum()) if w[mask].sum() > 0 else float("nan")
    with_f, without = value(ok), value(keep)
    if not np.isfinite(without) or without == 0:
        return None
    eff = (with_f - without) / abs(without)
    if abs(eff) < 0.05:
        return None
    word = "total" if agg == "sum" else "average"
    return (f"{len(rows):,} flagged values {'raise' if eff > 0 else 'lower'} this {word} by {nice(abs(eff), pct=True)} "
            f"({nice(without)} without them). They can be left out in the cleaning settings.")


def kpis(ctx: Context, result_summary: dict) -> list[dict]:
    cards = []
    stats = summary_stats(ctx)
    gran = ctx.choose_granularity() if ctx.time else None
    for m in measure_importance(ctx)[:3]:
        st = stats[m]
        agg = st["agg"]
        value = st["sum"] if agg == "sum" else st["mean"]
        card = {"kind": "measure", "label": with_agg(m, "sum" if agg == "sum" else "mean", capital=True)
                + (f" (weighted by {ctx.weight})" if ctx.weight else ""), "column": m,
                "value": value, "display": nice(value)}
        note = flag_effect(ctx, m, agg)
        if note:
            card["note"] = note
        if gran:
            t = trend_numbers(ctx, m, gran=gran)
            s = ctx.series(m, gran, agg).dropna(subset=["value"])
            if len(s) >= 2:
                card["sparkline"] = [float(v) for v in s["value"].tail(36)]
                card["spark_labels"] = [period_label(p, gran) for p in s["period"].tail(36)]
            if t and np.isfinite(t["pct"]):
                card["change"] = t["pct"]
                card["change_text"] = (f"{'up' if t['pct'] >= 0 else 'down'} {nice(abs(t['pct']), pct=True)} "
                                       f"from {t['from']} to {t['to']}")
        cards.append(card)
    # highest and lowest category for the main measure
    lead = measure_importance(ctx)[:1]
    best = None
    for dim in ctx.dims:
        for m in lead:
            ins = _ins(ctx, f"group:{dim}|{m}")
            if ins and ins.score < 0.19:
                continue
            if ins and (best is None or ins.score > best.score):
                best = ins
    if best:
        dim, m = best.columns
        agg = best.details["agg"]
        cards.append({"kind": "category", "label": f"Highest {dim} by {with_agg(m, 'sum' if agg == 'sum' else 'mean')}",
                      "column": dim, "value": best.details["top_value"], "display": lab(dim, best.details["top"]),
                      "sub": f"{nice(best.details['top_value'])}; lowest: {lab(dim, best.details['bottom'])} "
                             f"({nice(best.details['bottom_value'])})"})
    cells, rows = result_summary.get("cells_fixed", 0), result_summary.get("rows_removed", 0)
    cards.append({"kind": "quality", "label": "Fixes made during cleaning", "value": cells + rows,
                  "display": f"{cells + rows:,}",
                  "sub": f"{cells:,} cell fixes, {rows:,} rows removed, {result_summary.get('flags', 0):,} values "
                         f"flagged"})
    return cards


def assemble(ctx: Context, ranked: list[dict], result_summary: dict, template: str | None = None,
             chosen_params: list[dict] | None = None) -> dict:
    auto_template = choose_template(ctx, ranked)
    template = template if template in TEMPLATES else auto_template
    if chosen_params is None:
        sections_available = {TYPES[c["params"]["type"]][1] for c in ranked if c["score"] >= 0.3}
        picks = select(ctx, ranked, template, k=min(MAX_CHARTS, max(TARGET_CHARTS, len(sections_available) + 2)))
        specs = [build(ctx, c["params"], _ins(ctx, c["insight"]) if c["insight"] else None, c["quality"])
                 for c in picks]
    else:
        specs = [build(ctx, p) for p in chosen_params]
    order = TEMPLATES[template]["order"]
    sections = []
    for sec in order:
        charts = [s["id"] for s in specs if s["section"] == sec]
        if charts:
            sections.append({"id": sec, "title": SECTION_TITLES[sec], "charts": charts})
    by_id = {s["id"]: s for s in specs}
    ordered = [by_id[cid] for sec in sections for cid in sec["charts"]]
    return {"template": template, "auto_template": auto_template, "section_order": order,
            "section_titles": SECTION_TITLES,
            "templates": [{"id": k, "label": v["label"]} for k, v in TEMPLATES.items()],
            "kpis": kpis(ctx, result_summary), "sections": sections, "charts": ordered,
            "settings": {"weight": ctx.weight, "excluded_flagged": ctx.excluded}}


# ---------------------------------------------------------------- details on demand
def details(ctx: Context, filters: list[dict]) -> dict:
    """Statistics for one clicked element: a category, a period, a region, a value range or a row."""
    df = ctx.df
    mask = pd.Series(True, index=df.index)
    title_parts = []
    for f in filters[:3]:
        col = f.get("column")
        if f.get("row") is not None:
            idx = int(f["row"])
            if idx not in df.index:
                raise ValueError("Unknown row.")
            mask &= df.index == idx
            title_parts.append(f"Row {idx + 1}")
        elif col not in df.columns:
            raise ValueError(f"Unknown column '{col}'.")
        elif "start" in f and "end" in f and col == ctx.time:
            start, end = pd.Timestamp(f["start"]), pd.Timestamp(f["end"])
            mask &= (ctx.tvals >= start) & (ctx.tvals < end)
            title_parts.append(f.get("label") or f"{start.date()} to {end.date()}")
        elif "min" in f and "max" in f:
            v = df[col]
            mask &= (v >= float(f["min"])) & (v <= float(f["max"]))
            title_parts.append(f"{col} {nice(float(f['min']))} to {nice(float(f['max']))}")
        else:
            mask &= df[col].astype(str) == str(f.get("value"))
            title_parts.append(f"{col} = {f.get('value')}")
    sub = df[mask]
    n = int(len(sub))
    out = {"title": "; ".join(title_parts), "rows": n, "share_of_rows": n / max(len(df), 1), "measures": [],
           "breakdowns": [], "trend": None, "sample": None}
    if n == 0:
        return out
    cat_filter = next((f for f in filters if f.get("column") in ctx.df.columns and "value" in f), None)
    for m in measure_importance(ctx)[:4]:
        agg = ctx.agg_of(m)
        v = sub[m].dropna()
        if v.empty:
            continue
        val = float(v.sum() if agg == "sum" else v.mean())
        overall = float(df[m].sum() if agg == "sum" else df[m].mean())
        item = {"column": m, "agg": agg, "value": val, "display": nice(val),
                "overall": overall, "overall_display": nice(overall)}
        if agg == "sum" and overall:
            item["share"] = val / overall
        if cat_filter:
            col = cat_filter["column"]
            g = df.groupby(df[col].astype(str), observed=True)[m].agg(agg).sort_values(ascending=False)
            if str(cat_filter["value"]) in g.index:
                item["rank"] = int(list(g.index).index(str(cat_filter["value"]))) + 1
                item["of"] = int(len(g))
        out["measures"].append(item)
    for d in [d for d in ctx.dims + ctx.wide_dims if not any(f.get("column") == d for f in filters)][:3]:
        vc = sub[d].astype(str).value_counts().head(3)
        out["breakdowns"].append({"column": d, "top": [{"value": str(k), "rows": int(v), "share": float(v / n)}
                                                       for k, v in vc.items()]})
    if ctx.time and not any(f.get("column") == ctx.time for f in filters) and n > 1:
        lead = measure_importance(ctx)[:1]
        gran = ctx.choose_granularity()
        if gran:
            s = ctx.series(lead[0] if lead else None, gran, mask=mask).dropna(subset=["value"])
            if len(s) >= 2:
                out["trend"] = {"column": lead[0] if lead else "rows", "labels": [period_label(p, gran) for p in s["period"]],
                                "values": [float(v) for v in s["value"]]}
    cols = [c for c in df.columns if c not in getattr(ctx, "pii", set())][:8]   # personal data is never listed
    head = sub[cols].head(5)
    out["sample"] = {"columns": cols, "rows": [[None if pd.isna(v) else (str(v.date()) if isinstance(v, pd.Timestamp)
                                                                           else v if isinstance(v, (int, float, str)) else str(v))
                                                for v in r] for r in head.itertuples(index=False)]}
    return out
