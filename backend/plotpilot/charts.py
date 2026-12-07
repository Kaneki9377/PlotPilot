"""Stage 5: chart library and quality-aware chart selection.

Chart selection has three steps, used by both Recommend and Dashboard mode:

1. Candidate generation matches the column roles found in analysis to the chart library
   (proposal Table II). Identifier and free-text columns are only used for top-N tables.
2. Scoring ranks the candidates: a readability prior for the chart type (position and length
   encodings first), plus the strength of the insight the chart shows. Readability rules are
   applied while generating: donuts only for five parts or fewer of a whole, top-N bars or a
   treemap above 15 categories, at most five lines, sampled scatter plots, never 3D.
3. The quality-aware adjustment lowers a chart's score when its columns had many filled-in,
   flagged or missing values, attaches warnings, and checks whether the chart's conclusion
   still holds without the filled-in values.

A chart is described by a small parameter dict (type, columns, aggregation, granularity,
filters). build() turns parameters into the data the browser draws, so swapping, drilling
down and changing the aggregation are all a new set of parameters computed on the back end.
"""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pandas as pd

from .analysis import (GRAN_ORDER, Context, Insight, _spearman, box_reason, complete_periods, group_numbers, lab,
                       measure_importance, nice, period_label, small_note, trend_numbers, trim_sparse, wagg,
                       with_agg)

PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#8C8C8C"]
OTHER = "#B8BEC8"

TYPES = {
    "line": ("Line chart", "trends", 0.85),
    "area": ("Area chart", "trends", 0.65),
    "column": ("Column chart", "trends", 0.7),
    "multiline": ("Multi-line chart", "trends", 0.75),
    "stacked_area": ("Stacked area chart", "trends", 0.6),
    "waterfall": ("Waterfall chart", "trends", 0.6),
    "bar": ("Sorted bar chart", "comparisons", 0.85),
    "donut": ("Donut chart", "comparisons", 0.5),
    "treemap": ("Treemap", "comparisons", 0.6),
    "sunburst": ("Sunburst chart", "comparisons", 0.5),
    "grouped_bar": ("Grouped bar chart", "comparisons", 0.6),
    "count_heatmap": ("Heatmap", "comparisons", 0.5),
    "table": ("Top-N table", "comparisons", 0.45),
    "box": ("Box plot", "distributions", 0.6),
    "histogram": ("Histogram", "distributions", 0.7),
    "scatter": ("Scatter plot", "relationships", 0.75),
    "bubble": ("Bubble chart", "relationships", 0.45),
    "corr_heatmap": ("Correlation heatmap", "relationships", 0.6),
    "choropleth": ("Filled map", "locations", 0.8),
    "point_map": ("Point map", "locations", 0.75),
}
AGGS = ("sum", "mean", "count", "median")
MAX_POINTS = 2000
TOP_N = 10


class ChartError(ValueError):
    pass


def chart_id(params: dict) -> str:
    raw = json.dumps(params, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _f(x):
    """numpy -> plain Python, NaN -> None."""
    if x is None:
        return None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return float(x) if math.isfinite(float(x)) else None
    return x


def _fl(seq):
    return [_f(v) for v in seq]


def _type_word(ctx: Context, col: str) -> str:
    t = ctx.types.get(col)
    return {"datetime": "a date column", "categorical": "a category column", "region": "a place column",
            "numeric": "numeric", "text": "a text column", "identifier": "an ID column",
            "latitude": "a latitude column", "longitude": "a longitude column"}.get(t, "a column")


def colors_for(ctx: Context, col: str) -> dict:
    """Same category, same color in every chart: colors follow the overall frequency of the labels."""
    if col not in ctx.colors:
        order = ctx.df[col].astype(str).value_counts().index
        ctx.colors[col] = {lab: PALETTE[i] if i < len(PALETTE) - 1 else OTHER for i, lab in enumerate(order)}
    return ctx.colors[col]


# ---------------------------------------------------------------- masks and validation
def _mask(ctx: Context, params: dict) -> pd.Series | None:
    mask = pd.Series(True, index=ctx.df.index)
    for col, val in (params.get("filter") or {}).items():
        mask &= ctx.df[col].astype(str) == str(val)
    per = params.get("period")
    if per and ctx.tvals is not None:
        start, end = pd.Timestamp(per["start"]), pd.Timestamp(per["end"])
        mask &= (ctx.tvals >= start) & (ctx.tvals < end)
    return None if bool(mask.all()) else mask


def validate(ctx: Context, params: dict) -> dict:
    """Check parameters that came from the browser before computing anything with them."""
    if not isinstance(params, dict) or params.get("type") not in TYPES:
        raise ChartError("Unknown chart type.")
    cols = set(ctx.df.columns)
    clean = {"type": params["type"]}
    for key in ("x", "y", "color", "size", "parent"):
        v = params.get(key)
        if v is not None:
            if v not in cols:
                raise ChartError(f"Unknown column '{v}'.")
            clean[key] = v
    if params.get("cols"):
        if not all(c in cols for c in params["cols"]):
            raise ChartError("Unknown column in chart.")
        clean["cols"] = list(params["cols"])[:12]
    if params.get("agg") is not None:
        if params["agg"] not in AGGS:
            raise ChartError("Unknown aggregation.")
        clean["agg"] = params["agg"]
    if params.get("top") is not None:
        clean["top"] = max(3, min(50, int(params["top"])))
    if params.get("gran") is not None:
        if params["gran"] not in GRAN_ORDER:
            raise ChartError("Unknown time granularity.")
        clean["gran"] = params["gran"]
    if params.get("filter"):
        f = params["filter"]
        if not isinstance(f, dict) or not all(k in cols for k in f):
            raise ChartError("Bad filter.")
        clean["filter"] = {k: str(v) for k, v in f.items()}
    if params.get("period"):
        p = params["period"]
        try:
            clean["period"] = {"start": str(pd.Timestamp(p["start"]).date()), "end": str(pd.Timestamp(p["end"]).date()),
                               "label": str(p.get("label", ""))[:40]}
        except Exception as exc:
            raise ChartError("Bad period.") from exc
    return clean


# ---------------------------------------------------------------- candidates
def _ins(ctx: Context, iid: str) -> Insight | None:
    return next((i for i in ctx.insights if i.id == iid), None)


def candidates(ctx: Context) -> list[dict]:
    """(params, insight id, base score) for every chart that fits the data."""
    out = []
    imp = measure_importance(ctx)
    imp_bonus = {m: 0.06 * (1 - i / max(len(imp), 1)) for i, m in enumerate(imp)}

    def add(params, iid=None, strength=None, bonus=0.0):
        ins = _ins(ctx, iid) if iid else None
        s = strength if strength is not None else (ins.score if ins else 0.2)
        prior = TYPES[params["type"]][2]
        b = bonus + max([imp_bonus.get(params.get(k), 0) for k in ("x", "y", "size")] or [0])
        out.append({"params": params, "insight": iid, "base": round(0.4 * prior + 0.6 * s + b, 4)})

    gran = ctx.choose_granularity() if ctx.time else None
    # time
    if ctx.time and gran:
        for m in ctx.measures:
            add({"type": "line", "x": ctx.time, "y": m, "gran": gran}, f"trend:{m}")
            add({"type": "column" if _n_periods(ctx, gran) <= 12 else "area", "x": ctx.time, "y": m, "gran": gran},
                f"trend:{m}", bonus=-0.05)
        if not ctx.panel:   # with one series per group the row count only says how many groups reported
            add({"type": "line", "x": ctx.time, "gran": gran}, "trend:Number of rows")
        for dim in ctx.dims:
            if ctx.nun[dim] > 12:
                continue
            for m in ctx.measures[:4]:
                g = _ins(ctx, f"group:{dim}|{m}")
                t = _ins(ctx, f"trend:{m}")
                s = 0.5 * (g.score if g else 0) + 0.5 * (t.score if t else 0)
                add({"type": "multiline", "x": ctx.time, "y": m, "color": dim, "gran": gran}, f"trend:{m}", s)
        wf = _waterfall_candidate(ctx)
        if wf:
            add(*wf)
    # categories
    # for each parent of a hierarchy, the measure whose differences between the parents are strongest
    parents = {}
    for par, _ in ctx.hierarchy:
        scored = [(_ins(ctx, f"group:{par}|{m}"), m) for m in ctx.measures]
        scored = [(g.score, m) for g, m in scored if g]
        if scored:
            parents[par] = max(scored)[1]
    for dim in ctx.dims:
        many = ctx.nun[dim] > 15
        for m in ctx.measures:
            iid = f"group:{dim}|{m}"
            g = _ins(ctx, iid)
            # a parent of a hierarchy (Category > Sub-Category): the bars drill down to the children on
            # click, so the chart covers both levels and ranks higher (this replaces the treemap)
            s = 0.5 + 0.5 * g.score if parents.get(dim) == m and g else None
            add({"type": "bar", "x": dim, "y": m, **({"top": TOP_N} if many else {})}, iid, s)
            if dim in ctx.regions and _best_measure_for(ctx, dim)[0] == m:
                # the map of this place column shows the same finding: the bar is used only when a
                # dashboard would otherwise have fewer than four charts
                out[-1]["fallback"] = True
            if ctx.agg_of(m) == "mean":
                # A bar chart of averages is easier to read; a box plot only when it shows what the
                # bars would hide (see box_reason). It stays available in the chart-type menu.
                if box_reason(ctx, dim, m):   # then it replaces the bar chart of the same columns
                    add({"type": "box", "x": dim, "y": m, **({"top": TOP_N} if many else {})}, iid, bonus=0.12)
            elif ctx.nun[dim] <= 5 and (ctx.df[m].dropna() >= 0).all():
                add({"type": "donut", "x": dim, "y": m}, iid, bonus=-0.1)
        if ctx.panel and dim == ctx.ts.group_column:
            continue   # rows per stock or per country only say how long each record is
        add({"type": "bar", "x": dim, **({"top": TOP_N} if many else {})}, f"share:{dim}")
        if ctx.nun[dim] <= 5:
            add({"type": "donut", "x": dim}, f"share:{dim}", bonus=-0.08)
    for dim in ctx.wide_dims:
        if dim in ctx.regions:
            continue
        for m in ctx.measures[:3]:
            add({"type": "bar", "x": dim, "y": m, "top": TOP_N}, None, 0.35)
    # Treemaps and sunbursts are not chosen automatically: the boxes are harder to compare than the bars
    # of a sorted bar chart. A hierarchy (Category > Sub-Category) is shown as a bar chart of the parent
    # that drills down to the children on click; both chart types stay in the chart-type menu.
    # two categories
    small = [d for d in ctx.dims if ctx.nun[d] <= 8]
    for i, a in enumerate(small):
        for b in small[i + 1:]:
            if (a, b) in ctx.hierarchy or (b, a) in ctx.hierarchy:
                continue
            s = _cramers_v(ctx.df[a], ctx.df[b])
            add({"type": "grouped_bar", "x": a, "color": b}, None, s)
            if ctx.nun[a] >= 5 and ctx.nun[b] >= 5:
                # 25 or more bars are hard to compare; a heatmap is easier then, and only then
                add({"type": "count_heatmap", "x": a, "color": b}, None, s, bonus=-0.05)
    # distributions
    for m in ctx.measures:
        add({"type": "histogram", "x": m}, f"dist:{m}")   # a box plot of one column only via the menu
    # relationships
    corr = [i for i in ctx.insights if i.kind == "correlation"]
    for ins in corr[:6]:
        a, b = ins.columns
        add({"type": "scatter", "x": a, "y": b}, ins.id)
    if len(corr) >= 1 and len(ctx.measures) >= 3:
        a, b = corr[0].columns
        third = next((m for m in ctx.measures if m not in (a, b)), None)
        if third:
            add({"type": "bubble", "x": a, "y": b, "size": third}, corr[0].id, bonus=-0.15)
    if len(ctx.measures) >= 3 and corr:
        strong = sum(1 for i in corr if abs(i.details.get("r", 0)) >= 0.5)
        top_r = max(abs(i.details.get("r", 0)) for i in corr)
        add({"type": "corr_heatmap", "cols": ctx.measures[:10]}, None, min(1.0, 0.5 * top_r + 0.1 * strong))
    # locations
    for col, info in ctx.regions.items():
        m, s = _best_measure_for(ctx, col)
        if m is None:
            continue   # a filled map shows a measure (sales, profit, a rate) by place, not a count of rows
        add({"type": "choropleth", "x": col, "y": m}, None, max(0.55, s))
        if col in ctx.wide_dims and m:   # many places: a top-10 bar of the same finding, as a last resort
            add({"type": "bar", "x": col, "y": m, "top": TOP_N}, None, 0.45 * max(0.55, s) + 0.2)
            out[-1]["fallback"] = True
    if ctx.latlon:
        m = ctx.measures[0] if ctx.measures else None
        add({"type": "point_map", "x": ctx.latlon[1], "y": ctx.latlon[0], **({"size": m} if m else {})}, None, 0.6)
    # details
    for t in ctx.texts[:2]:
        for m in [mm for mm in ctx.measures if ctx.agg_of(mm) == "sum"][:2]:
            add({"type": "table", "x": t, "y": m, "top": TOP_N}, None, 0.35)
    return out


def _n_periods(ctx, gran):
    per = ctx.periods(gran).dropna()
    return per.nunique()


def _cramers_v(a: pd.Series, b: pd.Series) -> float:
    tab = pd.crosstab(a, b)
    if tab.size == 0 or min(tab.shape) < 2:
        return 0.0
    n = tab.values.sum()
    exp = np.outer(tab.sum(axis=1), tab.sum(axis=0)) / n
    chi2 = float(((tab.values - exp) ** 2 / np.where(exp == 0, 1, exp)).sum())
    return float(math.sqrt(chi2 / (n * (min(tab.shape) - 1))))


def _best_measure_for(ctx: Context, col: str) -> tuple[str | None, float]:
    """The measure to color a map or a top-N bar by: the most important measure whose values
    differ between places, else the one that differs most."""
    for m in measure_importance(ctx)[:3]:
        g = group_numbers(ctx, col, m)
        if not g:
            continue
        s = math.sqrt(max(g["eta2"], 0)) if np.isfinite(g["eta2"]) else 0
        if ctx.agg_of(m) == "sum":
            s = max(s, g["concentration"]) + 0.1
        if s >= 0.3:
            return m, min(1.0, s)
    best, score = None, 0.0
    for m in ctx.measures:
        g = group_numbers(ctx, col, m)
        if not g:
            continue
        s = math.sqrt(max(g["eta2"], 0)) if np.isfinite(g["eta2"]) else 0
        if ctx.agg_of(m) == "sum":
            s = max(s, g["concentration"]) + 0.1
        if s > score:
            best, score = m, s
    return best, min(1.0, score)


def _waterfall_candidate(ctx: Context):
    sums = [m for m in ctx.measures if ctx.agg_of(m) == "sum"]
    if not sums or ctx.tvals is None:
        return None
    years = ctx.tvals.dt.year
    counts = years.value_counts().sort_index()
    if len(counts) < 2:
        return None
    dims = [d for d in ctx.dims if 2 <= ctx.nun[d] <= 10]
    if not dims:
        return None
    m = sums[0]
    dim = max(dims, key=lambda d: (_ins(ctx, f"group:{d}|{m}").score if _ins(ctx, f"group:{d}|{m}") else 0))
    return ({"type": "waterfall", "x": dim, "y": m}, f"trend:{m}", 0.45)


# ---------------------------------------------------------------- quality-aware adjustment
def quality_check(ctx: Context, params: dict, ins: Insight | None) -> dict:
    t = params["type"]
    cols = [c for c in (params.get("x"), params.get("y"), params.get("color"), params.get("size"),
                        params.get("parent")) if c] + list(params.get("cols") or [])
    measures = [c for c in cols if ctx.types.get(c) == "numeric"]
    rel = min([ctx.quality.get(c, {}).get("score", 1.0) for c in cols] or [1.0])
    factor = 0.5 + 0.5 * rel
    warnings, minor = [], []
    kind = {"trends": "trend", "comparisons": "comparison", "distributions": "distribution",
            "relationships": "relationship", "locations": "map"}[TYPES[t][1]]
    n = max(ctx.n, 1)
    if t == "corr_heatmap":
        filled = [c for c in cols if ctx.quality.get(c, {}).get("filled_pct", 0) >= 5]
        if filled:
            warnings.append(f"{len(filled)} of {len(cols)} columns have 5% or more filled-in values "
                            f"({', '.join(filled[:3])}{'...' if len(filled) > 3 else ''}).")
    else:
        for c in measures + [c for c in cols if c not in measures]:
            q = ctx.quality.get(c)
            if not q:
                continue
            if q["filled_pct"] >= 5:
                w = f"{q['filled_pct']:.0f}% of {c} was filled in automatically"
                warnings.append(w + ("; treat this " + kind + " with caution." if q["filled_pct"] >= 20 else "."))
            if q["missing"] / n >= 0.1:
                warnings.append(f"{100 * q['missing'] / n:.0f}% of {c} is missing and left out.")
            if c in measures and q["flagged"] / n >= 0.02 and t in ("histogram", "box", "scatter", "bubble",
                                                                      "line", "area", "column"):
                minor.append(f"{q['flagged']:,} {c} values ({100 * q['flagged'] / n:.0f}%) were flagged as "
                             f"unusual; they are included.")
    # does the conclusion survive without the filled-in values?
    changed = False
    if ins is not None and any(c in ctx.filled and ctx.filled[c].any() for c in measures):
        if ins.kind == "trend" and t in ("line", "area", "column", "multiline", "stacked_area") and len(ins.columns) > 1:
            m = ins.columns[1]
            alt = trend_numbers(ctx, m, drop_filled=True, gran=ins.details.get("gran"))
            pct = ins.details.get("pct")
            if alt and pct is not None and np.isfinite(alt["pct"]) and np.isfinite(pct):
                if np.sign(alt["pct"]) != np.sign(pct) or abs(alt["pct"] - pct) >= max(0.05, 0.2 * abs(pct)):
                    warnings.append(f"Without the filled-in values the change would be "
                                    f"{'+' if alt['pct'] >= 0 else '-'}{nice(abs(alt['pct']), pct=True)} instead of "
                                    f"{'+' if pct >= 0 else '-'}{nice(abs(pct), pct=True)}.")
                    changed = True
        elif ins.kind == "group" and t in ("bar", "box", "donut", "treemap"):
            dim, m = ins.columns
            alt = group_numbers(ctx, dim, m, drop_filled=True)
            if alt and alt["top"] != ins.details.get("top"):
                warnings.append(f"Without the filled-in values, {alt['top']} would be highest instead of "
                                f"{ins.details.get('top')}.")
                changed = True
    if changed:
        factor *= 0.8
    warnings = (warnings + minor)[:3]
    return {"reliability": round(rel, 3), "factor": round(factor, 3), "warnings": warnings,
            "conclusion_changes": changed}


# ---------------------------------------------------------------- ranking
def rank(ctx: Context) -> list[dict]:
    ranked = []
    seen = set()
    for c in candidates(ctx):
        key = json.dumps(c["params"], sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        ins = _ins(ctx, c["insight"]) if c["insight"] else None
        q = quality_check(ctx, c["params"], ins)
        ranked.append({**c, "quality": q, "score": round(c["base"] * q["factor"], 4)})
    ranked.sort(key=lambda c: -c["score"])
    return ranked


def recommend(ctx: Context, ranked: list[dict], k: int = 10) -> list[dict]:
    """Top k with variety: at most two charts of one type and three charts per column."""
    picked, per_type, per_col = [], {}, {}
    for c in ranked:
        if c.get("fallback"):
            continue
        p = c["params"]
        t = p["type"]
        cols = [v for v in (p.get("x"), p.get("y"), p.get("color")) if v]
        if per_type.get(t, 0) >= 2 or any(per_col.get(col, 0) >= 3 for col in cols):
            continue
        if any(_same_view(p, q["params"]) for q in picked):
            continue
        picked.append(c)
        per_type[t] = per_type.get(t, 0) + 1
        for col in cols:
            per_col[col] = per_col.get(col, 0) + 1
        if len(picked) == k:
            break
    return picked


def _view_key(p: dict) -> tuple:
    t, x, y = p["type"], p.get("x"), p.get("y")
    fam = TYPES[t][1] + ("-geo" if t in ("choropleth", "point_map") else "")
    if t == "box":
        # a box plot by category compares groups like a bar chart; without a category it is a distribution
        fam, x, y = ("comparisons", x, y) if x else ("distributions", y, None)
    elif t == "histogram":
        y = None
    return fam, x, y, p.get("color")


def _same_view(a: dict, b: dict) -> bool:
    """Two charts that show the same finding: line vs area of one measure, histogram vs box plot of one
    measure, or bar vs box plot of one measure by the same category."""
    return _view_key(a) == _view_key(b)


def alternatives(ctx: Context, params: dict) -> list[dict]:
    t, x, y, color = params["type"], params.get("x"), params.get("y"), params.get("color")
    out = []
    if t in ("line", "area", "column"):
        out = ["line", "area", "column"]
    elif t in ("multiline", "stacked_area"):
        out = ["multiline", "stacked_area"]
    elif t in ("bar", "donut", "treemap", "box") and x and ctx.types.get(x) != "numeric":
        out = ["bar", "treemap"]
        agg = params.get("agg") or ctx.agg_of(y)
        if y and agg in ("mean", "median"):
            out.append("box")
        if ctx.nun.get(x, 99) <= 5 and agg in ("sum", "count"):
            out.append("donut")
        if x in ctx.regions and y:   # a map only for a measure, not for a count of rows
            out.append("choropleth")
    elif t in ("treemap", "sunburst") and params.get("parent"):
        out = ["treemap", "sunburst"]
    elif t in ("histogram", "box") and not x or t == "histogram":
        out = ["histogram", "box"]
    elif t in ("grouped_bar", "count_heatmap"):
        out = ["grouped_bar", "count_heatmap"]
    elif t == "choropleth":
        out = ["choropleth", "bar"]
    return [{"type": a, "label": TYPES[a][0]} for a in dict.fromkeys(out)]


def swap(ctx: Context, params: dict, new_type: str) -> dict:
    p = {k: v for k, v in params.items() if k not in ("type",)}
    p["type"] = new_type
    if new_type == "box" and params["type"] == "histogram":
        p = {"type": "box", "y": params["x"]}
    elif new_type == "histogram" and params["type"] == "box" and not params.get("x"):
        p = {"type": "histogram", "x": params["y"]}
    elif new_type == "bar" and params["type"] == "choropleth":
        if ctx.nun.get(params["x"], 0) > 15:
            p.setdefault("top", TOP_N)
    elif new_type == "donut":
        p.pop("top", None)
    return p


# ---------------------------------------------------------------- building chart data
WEIGHTED_TYPES = {"line", "area", "column", "multiline", "stacked_area", "bar", "donut", "choropleth",
                  "grouped_bar", "count_heatmap"}


def build(ctx: Context, params: dict, ins: Insight | None = None, quality: dict | None = None) -> dict:
    t = params["type"]
    fn = BUILDERS[t]
    mask = _mask(ctx, params)
    data, meta = fn(ctx, params, mask)
    label, section, _ = TYPES[t]
    if section == "distributions" and t == "box" and params.get("x"):
        section = "comparisons"
    if ins is None:
        ins = _matching_insight(ctx, params)
    q = quality or quality_check(ctx, params, ins)
    weighted = bool(ctx.weight) and t in WEIGHTED_TYPES
    if weighted:
        meta["note"] = ((meta.get("note") or "") + f" Totals, averages and counts are weighted by {ctx.weight}.").strip()
        for k in ("subtitle", "x_title", "y_title", "auto_title"):
            if isinstance(meta.get(k), str):
                meta[k] = meta[k].replace("Number of rows", "Weighted count")
    auto = meta.pop("auto_title", None)
    auto_cap = meta.pop("auto_caption", None)
    title = meta.pop("title", None) or (ins.title if ins and not params.get("filter") and not params.get("period")
                                        and params.get("gran") in (None, ins.details.get("gran"))
                                        and params.get("agg") in (None, ins.details.get("agg"))
                                        and not params.get("top") else None) \
        or auto or meta["subtitle"]
    spec = {
        "id": chart_id(params), "params": params, "type": t, "label": label, "section": section,
        "title": title, "subtitle": meta.pop("subtitle"),
        "caption": meta.pop("caption", None) or (ins.text if ins and title == ins.title else None)
        or (auto_cap if title == auto else None),
        "explanation": explain(ctx, params, ins, meta),
        "warnings": q["warnings"], "reliability": q["reliability"],
        "data": data, "meta": meta,
        "alternatives": alternatives(ctx, params),
        "insight": ins.id if ins else None,
    }
    if weighted:     # a count of rows is now a sum of weights
        for k in ("title", "caption"):
            if isinstance(spec[k], str):
                spec[k] = spec[k].replace("Number of rows", "Weighted count").replace("number of rows", "weighted count")
    return spec


def _matching_insight(ctx: Context, p: dict) -> Insight | None:
    t = p["type"]
    if t in ("line", "area", "column") and p.get("x") == ctx.time:
        return _ins(ctx, f"trend:{p.get('y') or 'Number of rows'}")
    if t in ("multiline", "stacked_area", "waterfall") and p.get("y"):
        return _ins(ctx, f"trend:{p['y']}")
    if t in ("bar", "box", "donut", "treemap") and p.get("x") and ctx.types.get(p["x"]) != "numeric":
        return _ins(ctx, f"group:{p['x']}|{p['y']}") if p.get("y") else _ins(ctx, f"share:{p['x']}")
    if t in ("treemap", "sunburst") and p.get("parent"):
        return _ins(ctx, f"group:{p['parent']}|{p.get('y')}")
    if t == "histogram" or (t == "box" and not p.get("x")):
        return _ins(ctx, f"dist:{p.get('x') or p.get('y')}")
    if t in ("scatter", "bubble"):
        return _ins(ctx, f"corr:{p['x']}|{p['y']}") or _ins(ctx, f"corr:{p['y']}|{p['x']}")
    return None


def explain(ctx: Context, p: dict, ins: Insight | None, meta: dict) -> str:
    """Template explanation that names the rule that chose the chart."""
    t, x, y = p["type"], p.get("x"), p.get("y")
    label = TYPES[t][0]
    finding = f" {ins.title}." if ins else ""
    if t in ("line", "area", "column"):
        agg = meta.get("agg")
        what = {"sum": "total", "mean": "average", "median": "median", "count": "count"}.get(agg, "value")
        why = (f"{x} is a date column and {y} is numeric, so its {what} per {meta.get('gran')} is shown over time"
               if y else f"{x} is a date column, so the number of rows per {meta.get('gran')} is shown over time")
    elif t in ("multiline", "stacked_area"):
        why = (f"{x} is a date column, {y} is numeric and {p['color']} splits it into "
               f"{meta.get('series_count', 'a few')} groups (five lines at most)")
    elif t == "waterfall":
        why = f"{y} is a total that changed between two years, and {x} shows which groups drove the change"
    elif t in ("bar", "donut", "treemap") and x and ctx.types.get(x) != "numeric":
        n = ctx.nun.get(x, 0)
        why = f"{x} is {_type_word(ctx, x)} with {n} values and {y or 'the row count'} is compared across them"
        if t == "bar" and p.get("top"):
            why += f" (the top {p['top']} are shown because there are more than 15)"
        child = next((c for (par, c) in ctx.hierarchy if par == x), None)
        if t == "bar" and child and not p.get("filter"):
            why += f"; click a bar to see its {child} values"
        if t == "donut":
            why += " (five parts or fewer that add up to a whole)"
    elif t in ("treemap", "sunburst"):
        why = f"{x} sits inside {p['parent']} (a hierarchy) and {y} is a total for each part"
    elif t == "box" and x:
        reason = box_reason(ctx, x, y) if y in ctx.measures else None
        if reason and not p.get("filter"):
            finding = f" {reason['title']}."
        why = (f"a box plot is used instead of a bar chart because {reason['why']}" if reason else
               f"{x} is {_type_word(ctx, x)} and {y} is numeric; the box plot shows the spread inside each group")
    elif t in ("histogram", "box"):
        why = f"{x or y} is one numeric column, so its distribution is shown"
    elif t == "scatter":
        why = f"{x} and {y} are both numeric"
    elif t == "bubble":
        why = f"{x}, {y} and {p.get('size')} are numeric; the third sets the bubble size"
    elif t == "corr_heatmap":
        why = f"there are {len(p.get('cols', []))} numeric columns, so all pairs are compared at once"
    elif t in ("grouped_bar", "count_heatmap"):
        why = f"{x} and {p.get('color')} are both category columns"
    elif t == "choropleth":
        why = f"{x} holds {'U.S. state' if ctx.regions.get(x, {}).get('scope') == 'usa' else 'country'} names"
    elif t == "point_map":
        why = f"{y} and {x} are coordinates"
    elif t == "table":
        why = f"{x} has many distinct values, so the leading {p.get('top', TOP_N)} are listed with exact numbers"
    else:
        why = "it fits the column types"
    return f"{label}: {why}.{finding}"


# ----- individual builders: each returns (data, meta)
def _agg(ctx, p):
    return p.get("agg") or ctx.agg_of(p.get("y"))


def _measure_name(y, agg):
    if y is None or agg == "count":
        return "Number of rows"
    return with_agg(y, agg, capital=True)


def _phrase(y, agg):
    """'total Sales', 'average age', 'number of rows' for use inside a sentence."""
    if y is None or agg == "count":
        return "number of rows"
    return with_agg(y, agg)


def _time(ctx, p, mask):
    if ctx.time is None:
        raise ChartError("This dataset has no date column.")
    gran = p.get("gran") or ctx.choose_granularity() or "year"
    agg = _agg(ctx, p)
    y = p.get("y")
    s = ctx.series(y, gran, agg, mask=mask).dropna(subset=["value"])
    if agg == "sum" and not p.get("period"):
        s = complete_periods(ctx, s, gran, agg)
    sparse = []
    if not p.get("period"):
        s, sparse = trim_sparse(s)
    vals = s["value"].astype(float)
    change = vals.pct_change()
    data = {"x": [str(per.start_time.date()) for per in s["period"]],
            "labels": [period_label(per, gran) for per in s["period"]],
            "y": _fl(vals), "n": _fl(s["n"]), "change": _fl(change), "avg": _f(vals.mean())}
    imax = int(np.nanargmax(vals.to_numpy())) if len(vals) else None
    data["highlight"] = imax
    drill = None
    if gran in ("year", "quarter") or (gran == "month" and len(s) <= 24):
        nxt = "month" if gran in ("year", "quarter") else "day"
        if ctx.periods(nxt).nunique() > 1.5 * ctx.periods(gran).nunique():
            drill = {"kind": "period", "next_gran": nxt}
    span = (f" in {p['period']['label']}" if p.get("period") and p["period"].get("label") else "")
    steady = ctx.steady_groups(gran, y) if agg in ("mean", "median") else None
    short = steady["total"] - steady["kept"] if steady else 0
    note = (f"Average of the {steady['kept']} {ctx.ts.group_column} series with data in most {gran}s. "
            + (f"1 series with a shorter record is" if short == 1 else f"{short} series with shorter records are")
            + " left out, so that series starting or stopping partway do not change the average by themselves."
            if steady else None)
    if sparse:
        left = ", ".join(period_label(x, gran) for x in sparse)
        note = ((note + " ") if note else "") + (f"{left} {'has' if len(sparse) == 1 else 'have'} very few rows "
                                                  f"and {'is' if len(sparse) == 1 else 'are'} not shown.")
    meta = {"subtitle": f"{_measure_name(y, agg)} per {gran}{span}", "gran": gran, "agg": agg, "note": note,
            "x_title": ctx.time, "y_title": _measure_name(y, agg), "date_axis": True,
            "click": {"kind": "period", "column": ctx.time, "gran": gran}, "drill": drill,
            "agg_options": ["sum", "mean", "count"] if y else ["count"],
            "gran_options": [] if p.get("period") else _gran_options(ctx)}
    return data, meta


def _gran_options(ctx: Context) -> list[str]:
    """Time levels that give between 2 and 120 periods and are not emptier than the data."""
    out = []
    for g in ("year", "quarter", "month", "week", "day"):
        per = ctx.periods(g).dropna()
        if per.empty:
            continue
        span = (per.max() - per.min()).n + 1
        if 2 <= per.nunique() <= 120 and per.nunique() / span >= 0.6:
            out.append(g)
    return out


def _multi(ctx, p, mask):
    gran = p.get("gran") or ctx.choose_granularity() or "year"
    agg = _agg(ctx, p)
    color = p["color"]
    totals = ctx.df.loc[mask if mask is not None else slice(None)].groupby(color, observed=True)[p["y"]].sum() \
        if p.get("y") else ctx.df[color].value_counts()
    keep = [str(k) for k in totals.sort_values(ascending=False).index[:5]]
    s = ctx.series(p.get("y"), gran, agg, mask=mask, color=color)
    s = s[s["c"].astype(str).isin(keep)]
    cmap = colors_for(ctx, color)
    series = []
    for lab in keep:
        part = s[s["c"].astype(str) == lab]
        series.append({"name": lab, "color": cmap.get(lab, OTHER),
                       "x": [str(per.start_time.date()) for per in part["period"]],
                       "labels": [period_label(per, gran) for per in part["period"]],
                       "y": _fl(part["value"].astype(float))})
    others = ctx.nun.get(color, 0) - len(keep)
    meta = {"subtitle": f"{_measure_name(p.get('y'), agg)} per {gran} by {color}", "gran": gran, "agg": agg,
            "x_title": ctx.time, "y_title": _measure_name(p.get("y"), agg), "date_axis": True,
            "series_count": len(keep), "note": f"Top {len(keep)} of {ctx.nun.get(color)} {color} values." if others > 0 else None,
            "click": {"kind": "period", "column": ctx.time, "gran": gran}}
    return {"series": series}, meta


def _bar(ctx, p, mask):
    x, y = p["x"], p.get("y")
    agg = _agg(ctx, p) if y else "count"
    frame = pd.DataFrame({"c": ctx.df[x].astype(str).where(ctx.df[x].notna())})
    if y:
        frame["v"] = ctx.df[y]
    if ctx.w is not None:
        frame["w"] = ctx.w
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    note = None
    if agg in ("mean", "median"):
        sizes = frame["c"].value_counts()
        small = sizes[sizes < (10 if len(frame) >= 1000 else 3)].index
        if len(small) and len(sizes) - len(small) >= 2:
            frame = frame[~frame["c"].isin(small)]
            note = f"{len(small)} {x} values with very few rows are left out."
    g = frame.groupby("c", observed=True)
    if ctx.w is not None:
        vals = wagg(frame, "c", agg if y else "count")["value"]
    else:
        vals = g.size() if agg == "count" else g["v"].agg(agg)
    vals = vals.astype(float).sort_values(ascending=False)
    counts = g.size()
    total = float(vals.sum()) if agg in ("sum", "count") else None
    top = p.get("top")
    shown = vals.head(top) if top else vals
    data = {"labels": [str(i) for i in shown.index], "values": _fl(shown), "n": _fl(counts.reindex(shown.index)),
            "share": _fl(shown / total) if total else None, "rank": list(range(1, len(shown) + 1)),
            "avg": _f(vals.mean()), "highlight": 0 if len(shown) else None,
            "colors": [colors_for(ctx, x).get(str(i), OTHER) for i in shown.index] if p["type"] in ("donut", "treemap") else None}
    hier_child = next((c for (par, c) in ctx.hierarchy if par == x), None)
    auto = auto_cap = None
    top_lab = lab(x, shown.index[0]) + small_note(int(counts[shown.index[0]]), int(len(frame))) if len(shown) else ""
    if len(shown) >= 2 and agg != "count":
        auto = f"{top_lab} has the highest {_phrase(y, agg)}"
        auto_cap = (f"{lab(x, shown.index[0])} has the highest {_phrase(y, agg)} ({nice(float(shown.iloc[0]))}); "
                    + (f"{lab(x, shown.index[0])} holds {nice(float(shown.iloc[0]) / total, pct=True)} of the total."
                       if total else f"the average across all {len(vals)} {x} values is {nice(float(vals.mean()))}."))
    elif len(shown) >= 2:
        auto = f"{lab(x, shown.index[0])} is the most common {x}"
        auto_cap = f"{lab(x, shown.index[0])} accounts for {nice(float(shown.iloc[0]) / total, pct=True)} of rows."
    meta = {"subtitle": f"{_measure_name(y, agg)} by {x}" + (f" (top {len(shown)} of {len(vals)})" if top and len(vals) > len(shown) else ""),
            "agg": agg, "x_title": x, "y_title": _measure_name(y, agg), "horizontal": len(shown) > 6 or
            max((len(l) for l in data["labels"]), default=0) > 12,
            "click": {"kind": "category", "column": x},
            "drill": {"kind": "hierarchy", "child": hier_child} if hier_child else None,
            "agg_options": ["sum", "mean", "count"] if y else ["count"],
            "top_options": [5, 10, 20] if len(vals) > 5 else None, "levels": int(len(vals)), "note": note,
            "auto_title": auto, "auto_caption": auto_cap}
    if p.get("filter"):
        meta["subtitle"] += " in " + ", ".join(f"{v}" for v in p["filter"].values())
    return data, meta


def _treemap(ctx, p, mask):
    if not p.get("parent"):
        data, meta = _bar(ctx, {**p, "top": p.get("top") or 30}, mask)
        return data, meta
    parent, child, y = p["parent"], p["x"], p.get("y")
    agg = "sum" if not y or ctx.agg_of(y) == "sum" else _agg(ctx, p)
    frame = ctx.df[[parent, child] + ([y] if y else [])].copy()
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    frame[parent] = frame[parent].astype(str)
    frame[child] = frame[child].astype(str)
    g = frame.groupby([parent, child], observed=True)
    v = (g.size() if not y else g[y].agg(agg)).astype(float).reset_index(name="v")
    v = v[v["v"] > 0]
    top_parent = frame.groupby(parent, observed=True)[y].agg(agg) if y else frame[parent].value_counts()
    cmap = colors_for(ctx, parent)
    labels, parents, values, ids, colors = [], [], [], [], []
    for par in top_parent.sort_values(ascending=False).index:
        sub = v[v[parent] == par]
        ids.append(f"p::{par}")
        labels.append(str(par))
        parents.append("")
        values.append(float(sub["v"].sum()))
        colors.append(cmap.get(str(par), OTHER))
        for _, r in sub.sort_values("v", ascending=False).iterrows():
            ids.append(f"c::{par}::{r[child]}")
            labels.append(str(r[child]))
            parents.append(f"p::{par}")
            values.append(float(r["v"]))
            colors.append(cmap.get(str(par), OTHER))
    data = {"ids": ids, "labels": labels, "parents": parents, "values": _fl(values), "colors": colors}
    meta = {"subtitle": f"{_measure_name(y, agg)} by {parent} and {child}", "agg": agg,
            "click": {"kind": "hierarchy", "parent": parent, "child": child}}
    return data, meta


def _box(ctx, p, mask):
    y, x = p["y"], p.get("x")
    frame = pd.DataFrame({"v": ctx.df[y]})
    if x:
        frame["c"] = ctx.df[x].astype(str).where(ctx.df[x].notna())
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    groups = [("All", frame["v"])] if not x else None
    if x:
        med = frame.groupby("c", observed=True)["v"].median().sort_values(ascending=False)
        order = list(med.index[: (p.get("top") or 30)])
        groups = [(lab, frame.loc[frame["c"] == lab, "v"]) for lab in order]
    boxes = []
    for lab, v in groups:
        if v.empty:
            continue
        q1, q2, q3 = (float(v.quantile(q)) for q in (0.25, 0.5, 0.75))
        iqr = q3 - q1
        lo = float(v[v >= q1 - 1.5 * iqr].min())
        hi = float(v[v <= q3 + 1.5 * iqr].max())
        boxes.append({"name": str(lab), "q1": q1, "median": q2, "q3": q3, "lowerfence": lo, "upperfence": hi,
                      "mean": float(v.mean()), "n": int(v.size)})
    meta = {"subtitle": f"Spread of {y}" + (f" by {x}" if x else ""), "x_title": x, "y_title": y,
            "click": {"kind": "category", "column": x} if x else None}
    reason = box_reason(ctx, x, y) if x and mask is None and y in ctx.measures else None
    if reason:
        meta["title"] = reason["title"]
    return {"boxes": boxes}, meta


def _hist(ctx, p, mask):
    x = p["x"]
    v = ctx.df[x] if mask is None else ctx.df.loc[mask, x]
    v = v.dropna().astype(float)
    if v.empty:
        raise ChartError("No values to show.")
    over = None
    zeros_note = None
    mode = v.mode().iloc[0] if len(v) else None
    if mode is not None and (v == mode).mean() >= 0.5 and (v != mode).sum() >= 20:
        zeros_note = f"{(v == mode).mean() * 100:.0f}% of the values are {nice(float(mode))} and are not shown."
        v = v[v != mode]
    upper, lower, under = float(v.max()), float(v.min()), None
    if abs(v.skew()) > 2 and len(v) > 50:
        q1, q3 = float(v.quantile(0.25)), float(v.quantile(0.75))
        iqr = q3 - q1 or (float(v.std()) or 1.0)
        if upper > q3 + 6 * iqr:
            upper = float(v.quantile(0.99))
            n_over = int((v > upper).sum())
            if n_over:
                over = {"from": upper, "count": n_over}
        if lower < q1 - 6 * iqr:
            lower = float(v.quantile(0.01))
            n_under = int((v < lower).sum())
            if n_under:
                under = {"to": lower, "count": n_under}
    body = v[(v <= upper) & (v >= lower)]
    edges = np.histogram_bin_edges(body, bins="auto")
    if len(edges) > 41:
        edges = np.linspace(float(body.min()), float(body.max()), 41)
    counts, edges = np.histogram(body, bins=edges)
    data = {"edges": _fl(edges), "counts": _fl(counts), "overflow": over, "underflow": under, "mean": _f(v.mean()),
            "median": _f(v.median()), "n": int(v.size)}
    note = " ".join(x for x in (
        zeros_note,
        f"{under['count']:,} values below {nice(under['to'])} are counted in the first bar." if under else None,
        f"{over['count']:,} values above {nice(over['from'])} are counted in the last bar." if over else None) if x) or None
    meta = {"subtitle": f"Distribution of {x}", "x_title": x, "y_title": "Number of rows", "note": note,
            "click": {"kind": "range", "column": x}}
    return data, meta


def _scatter(ctx, p, mask):
    x, y, size = p["x"], p["y"], p.get("size")
    cols = [x, y] + ([size] if size else [])
    frame = ctx.df[cols] if mask is None else ctx.df.loc[mask, cols]
    frame = frame.dropna()
    n = len(frame)
    limit = 500 if size else MAX_POINTS
    shown = frame.sample(limit, random_state=0) if n > limit else frame
    logx = bool(frame[x].min() > 0 and frame[x].skew() > 2)
    logy = bool(frame[y].min() > 0 and frame[y].skew() > 2)
    fx = np.log10(frame[x]) if logx else frame[x]
    fy = np.log10(frame[y]) if logy else frame[y]
    trend = None
    if n >= 5 and fx.std() > 0:
        slope, icpt = np.polyfit(fx.astype(float), fy.astype(float), 1)
        gx = np.linspace(float(fx.min()), float(fx.max()), 40)
        gy = slope * gx + icpt
        trend = {"x": _fl(10 ** gx if logx else gx), "y": _fl(10 ** gy if logy else gy)}
    r = _spearman(frame[x], frame[y])
    data = {"x": _fl(shown[x].astype(float)), "y": _fl(shown[y].astype(float)),
            "rows": [int(i) for i in shown.index], "trend": trend, "r": _f(r), "log_x": logx, "log_y": logy,
            "size": _fl(shown[size].astype(float)) if size else None}
    meta = {"subtitle": f"{y} against {x}" + (f", size = {size}" if size else ""), "x_title": x, "y_title": y,
            "note": f"{len(shown):,} of {n:,} points shown." if n > len(shown) else None,
            "click": {"kind": "row"}}
    return data, meta


def _corr(ctx, p, mask):
    cols = p["cols"]
    frame = ctx.df[cols] if mask is None else ctx.df.loc[mask, cols]
    m = frame.rank().corr()
    data = {"labels": cols, "z": [[_f(v) for v in row] for row in m.to_numpy()]}
    a = m.where(~np.eye(len(cols), dtype=bool)).abs().stack()
    title = None
    if len(a):
        i, j = a.idxmax()
        title = f"{i} and {j} are the most closely related pair (r = {m.loc[i, j]:.2f})"
    return data, {"subtitle": "Rank correlation between numeric columns", "title": title, "click": {"kind": "pair"}}


def _two_dims(ctx, p, mask):
    a, b = p["x"], p["color"]
    frame = ctx.df[[a, b]] if mask is None else ctx.df.loc[mask, [a, b]]
    frame = frame.dropna().astype(str)
    ta = frame[a].value_counts().index[:12]
    tb = frame[b].value_counts().index[:8 if p["type"] == "grouped_bar" else 12]
    if ctx.w is not None:
        w = ctx.w.reindex(frame.index)
        ok = w.notna()
        tab = pd.crosstab(frame.loc[ok, a], frame.loc[ok, b], values=w[ok], aggfunc="sum").fillna(0)
        tab = tab.reindex(index=ta, columns=tb, fill_value=0)
    else:
        tab = pd.crosstab(frame[a], frame[b]).reindex(index=ta, columns=tb, fill_value=0)
    cmap = colors_for(ctx, b)
    data = {"x": [str(i) for i in tab.index], "series": [{"name": str(c), "color": cmap.get(str(c), OTHER),
                                                         "y": _fl(tab[c])} for c in tab.columns],
            "z": [_fl(row) for row in tab.to_numpy()], "y": [str(c) for c in tab.columns]}
    meta = {"subtitle": f"Number of rows by {a} and {b}", "x_title": a, "y_title": "Number of rows",
            "click": {"kind": "cell", "columns": [a, b]}}
    return data, meta


def _choropleth(ctx, p, mask):
    x, y = p["x"], p.get("y")
    info = ctx.regions.get(x)
    if not info:
        raise ChartError(f"{x} is not recognized as states or countries.")
    agg = _agg(ctx, p) if y else "count"
    frame = pd.DataFrame({"c": ctx.df[x].astype(str).where(ctx.df[x].notna())})
    if y:
        frame["v"] = ctx.df[y]
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    if ctx.w is not None:
        frame["w"] = ctx.w.reindex(frame.index)
        frame = frame.dropna(subset=["w"])
    frame["code"] = frame["c"].map(info["codes"])
    frame = frame.dropna(subset=["code"])
    if agg in ("mean", "median"):
        sizes = frame["code"].value_counts()
        frame = frame[frame["code"].isin(sizes[sizes >= (10 if len(frame) >= 1000 else 3)].index)]
    g = frame.groupby("code", observed=True)
    if ctx.w is not None:
        vals = wagg(frame, "code", agg if y else "count")["value"].astype(float)
    else:
        vals = (g.size() if agg == "count" else g["v"].agg(agg)).astype(float)
    names = g["c"].agg(lambda s: s.value_counts().index[0])
    counts = g.size()
    rank = vals.rank(ascending=False, method="min")
    data = {"locations": list(vals.index), "values": _fl(vals), "names": [str(names[c]) for c in vals.index],
            "n": _fl(counts.reindex(vals.index)), "rank": _fl(rank), "scope": info["scope"],
            "locationmode": info["locationmode"], "avg": _f(vals.mean())}
    top = vals.idxmax() if len(vals) else None
    title = (f"{names[top]}{small_note(int(counts[top]), int(len(frame)))} has the highest {_phrase(y, agg)}"
             if top is not None else None)
    caption = None
    if top is not None:
        low = vals.idxmin()
        caption = (f"{names[top]} has the highest {_phrase(y, agg)} ({nice(vals[top])}) and "
                   f"{names[low]} the lowest ({nice(vals[low])}).")
    meta = {"subtitle": f"{_measure_name(y, agg)} by {x}", "title": title, "caption": caption, "agg": agg,
            "click": {"kind": "category", "column": x}, "agg_options": ["sum", "mean"] if y else ["count"]}
    return data, meta


def _point_map(ctx, p, mask):
    lon, lat, size = p["x"], p["y"], p.get("size")
    cols = [lat, lon] + ([size] if size else [])
    frame = ctx.df[cols] if mask is None else ctx.df.loc[mask, cols]
    frame = frame.dropna()
    n = len(frame)
    shown = frame.sample(3000, random_state=0) if n > 3000 else frame
    in_us = bool(shown[lat].between(18, 72).mean() > 0.95 and shown[lon].between(-170, -60).mean() > 0.95)
    data = {"lat": _fl(shown[lat]), "lon": _fl(shown[lon]), "rows": [int(i) for i in shown.index],
            "value": _fl(shown[size]) if size else None, "scope": "usa" if in_us else "world"}
    meta = {"subtitle": "Locations" + (f" colored by {size}" if size else ""),
            "note": f"{len(shown):,} of {n:,} points shown." if n > len(shown) else None, "click": {"kind": "row"}}
    return data, meta


def _waterfall(ctx, p, mask):
    x, y = p["x"], p["y"]
    years = ctx.tvals.dt.year
    frame = pd.DataFrame({"year": years, "c": ctx.df[x].astype(str), "v": ctx.df[y]})
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    yrs = sorted(frame["year"].unique())
    if len(yrs) < 2:
        raise ChartError("A waterfall chart needs at least two years.")
    y0, y1 = int(yrs[-2]), int(yrs[-1])
    a = frame[frame["year"] == y0].groupby("c")["v"].sum()
    b = frame[frame["year"] == y1].groupby("c")["v"].sum()
    delta = b.subtract(a, fill_value=0).sort_values(key=lambda s: -s.abs())
    labels = [str(y0)] + [str(i) for i in delta.index] + [str(y1)]
    values = [float(a.sum())] + _fl(delta) + [float(b.sum())]
    kinds = ["absolute"] + ["relative"] * len(delta) + ["total"]
    biggest = delta.index[0] if len(delta) else None
    pct = (b.sum() - a.sum()) / abs(a.sum()) if a.sum() else float("nan")
    title = f"{with_agg(y, 'sum', capital=True)} {'rose' if pct >= 0 else 'fell'} {nice(abs(pct), pct=True)} from {y0} to {y1}"
    caption = (f"{biggest} changed the most ({'+' if delta.iloc[0] >= 0 else ''}{nice(float(delta.iloc[0]))})."
               if biggest is not None else None)
    meta = {"subtitle": f"Change in {with_agg(y, 'sum')} from {y0} to {y1} by {x}", "title": title, "caption": caption,
            "click": {"kind": "category", "column": x}}
    return {"labels": labels, "values": values, "measure": kinds}, meta


def _table(ctx, p, mask):
    x, y = p["x"], p["y"]
    agg = _agg(ctx, p)
    others = [m for m in ctx.measures if m != y][:3]
    frame = ctx.df[[x, y] + others] if mask is None else ctx.df.loc[mask, [x, y] + others]
    frame = frame.dropna(subset=[x])
    g = frame.groupby(x, observed=True)
    main = g[y].agg(agg).sort_values(ascending=False)
    total = float(main.sum()) if agg == "sum" else None
    top = main.head(p.get("top") or TOP_N)
    cols = [x, _measure_name(y, agg), "Share", "Rows"] + [_measure_name(m, ctx.agg_of(m)) for m in others]
    rows = []
    for k, v in top.items():
        sub = g.get_group(k)
        rows.append([str(k), _f(v), _f(v / total) if total else None, int(len(sub))] +
                    [_f(sub[m].agg(ctx.agg_of(m))) for m in others])
    meta = {"subtitle": f"Top {len(top)} {x} by {_phrase(y, agg)}",
            "title": f"{top.index[0]} leads {x} by {_phrase(y, agg)}" if len(top) else None,
            "click": {"kind": "category", "column": x}}
    return {"columns": cols, "rows": rows, "bar_max": _f(top.max()) if len(top) else None}, meta


BUILDERS = {"line": _time, "area": _time, "column": _time, "multiline": _multi, "stacked_area": _multi,
            "bar": _bar, "donut": _bar, "treemap": _treemap, "sunburst": _treemap, "box": _box,
            "histogram": _hist, "scatter": _scatter, "bubble": _scatter, "corr_heatmap": _corr,
            "grouped_bar": _two_dims, "count_heatmap": _two_dims, "choropleth": _choropleth,
            "point_map": _point_map, "waterfall": _waterfall, "table": _table}
