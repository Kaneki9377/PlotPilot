"""Stage 4: automatic analysis.

Works on the cleaned table and finds patterns worth showing. Every finding becomes an
Insight with a score from 0 to 1 that measures its strength (size of a change, of a
correlation, of a difference between groups). Insights decide which charts are chosen and
supply the captions shown under them.

    trend        overall change of a measure over time, plus the largest rise and drop
    correlation  two measures that move together (Spearman rank correlation)
    group        a measure that differs between categories (eta squared / share of the total)
    share        one category holding a large share of the rows
    distribution skew and the middle 50% of a measure
    outliers     share of a measure's values flagged as unusual during cleaning
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .cleaning import CleanResult
from .geo import map_region
from .profiling import _ZIP_HINT, time_values

ADDITIVE = re.compile(r"(sales|revenue|profit|amount|quantity|qty|units|count|orders|cost|spend|volume|"
                      r"visits|cases|bookings|tickets|items|total|population)", re.I)
NOT_ADDITIVE = re.compile(r"(rate|ratio|pct|percent|share|avg|average|mean|median|score|index|price|"
                          r"expectancy|temperature|temp|age|per|discount|level|concentration|aqi|bmi)", re.I)

# finest first; (name, pandas period code)
GRANULARITIES = [("day", "D"), ("week", "W"), ("month", "M"), ("quarter", "Q"), ("year", "Y")]
GRAN_ORDER = [g for g, _ in GRANULARITIES]
MAX_PERIODS = 60
MAX_DIM_LEVELS = 30          # more levels than this: only top-N charts, maps and tables
MAX_MEASURES = 10


@dataclass
class Insight:
    id: str
    kind: str
    columns: list
    score: float
    title: str
    text: str
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- formatting
def nice(x, pct: bool = False) -> str:
    """Short number format shared by captions and KPI cards: 1.2K, 3.4M, 45%."""
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "n/a"
    if pct:
        return f"{x * 100:.0f}%" if abs(x) >= 0.1 else f"{x * 100:.1f}%"
    a = abs(x)
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            v = x / div
            return f"{v:.3g}{suf}" if abs(v) < 1000 else f"{v:.0f}{suf}"
    if a >= 100:
        return f"{x:.0f}"
    if a >= 1:
        return f"{x:.3g}" if a < 10 else f"{x:.1f}".rstrip("0").rstrip(".")
    return f"{x:.2g}"


def period_label(p: pd.Period, gran: str) -> str:
    if gran == "year":
        return str(p.year)
    if gran == "quarter":
        return f"{p.year} Q{p.quarter}"
    if gran == "month":
        return p.start_time.strftime("%b %Y")
    if gran == "week":
        return "Week of " + p.start_time.strftime("%d %b %Y").lstrip("0")
    return p.start_time.strftime("%d %b %Y").lstrip("0")


# ---------------------------------------------------------------- context
class Context:
    """Everything later stages need about one cleaned dataset."""

    def __init__(self, result: CleanResult):
        self.result = result
        self.df = result.df
        self.n = len(self.df)
        self.types = {c: t for c, (t, _) in result.types.items()}
        self.ts = result.time_series
        self.quality = {k: v for k, v in result.quality.items() if not k.startswith("_")}
        self.filled = {c: self.df.index.isin(list(rows)) for c, rows in result.filled.items()}
        self.flags = result.flags
        self.panel = bool(self.ts.is_time_series and self.ts.group_column)
        cfg = result.config
        w = getattr(cfg, "weight", None)
        self.weight = w if w in self.df.columns and pd.api.types.is_numeric_dtype(self.df[w]) else None
        self.w = self.df[self.weight].where(self.df[self.weight] > 0) if self.weight else None
        self.excluded = self._exclude_flagged() if getattr(cfg, "exclude_flagged", False) else 0
        # columns that may identify people (names, e-mails, birth dates...) are never charted
        self.pii = {p.name for p in result.profiles if getattr(p, "pii", None)}
        self._roles()
        self.insights: list[Insight] = []
        self.colors: dict = {}

    def _exclude_flagged(self) -> int:
        """Leave flagged numbers (outliers, invalid values, cross-column problems) out of every total
        and average by treating them as missing in the analysis copy of the table. Returns how many."""
        if not len(self.flags):
            return 0
        fl = self.flags[self.flags["category"].isin(("outliers", "invalid", "cross_column"))]
        df = self.df.copy()
        count = 0
        for col, rows in fl.groupby("column")["row"]:
            if col in df.columns and pd.api.types.is_numeric_dtype(df[col]) and col != self.weight:
                idx = df.index.intersection(pd.Index(rows.unique()))
                count += int(df.loc[idx, col].notna().sum())
                df.loc[idx, col] = np.nan
        self.df = df
        return count

    # ----- roles
    def _roles(self):
        df = self.df[[c for c in self.df.columns if c not in self.pii]]
        types = self.types
        nun = {c: df[c].nunique(dropna=True) for c in df.columns}
        miss = {c: float(df[c].isna().mean()) for c in df.columns}

        meas = [c for c in df.columns if types[c] == "numeric" and nun[c] >= 3 and miss[c] < 0.6
                and pd.api.types.is_numeric_dtype(df[c]) and c != self.weight]
        meas.sort(key=lambda c: miss[c])
        self.measures = meas[:MAX_MEASURES]

        dims, wide = [], []
        for c in df.columns:
            if types[c] not in ("categorical", "region") or miss[c] >= 0.5 or nun[c] < 2:
                continue
            if _ZIP_HINT.search(c):
                continue
            if nun[c] <= MAX_DIM_LEVELS:
                dims.append(c)
            elif nun[c] < 0.5 * self.n:
                wide.append(c)
        self.dims, self.wide_dims = dims, wide
        self.texts = [c for c in df.columns if types[c] == "text" and 2 < nun[c] < self.n]

        self.time = None
        if self.ts.is_time_series and self.ts.time_column:
            self.time = self.ts.time_column
        else:
            for c in df.columns:
                if types[c] == "datetime" and nun[c] >= 5:
                    self.time = c
                    break
        self.tvals = time_values(self.time, df[self.time]) if self.time else None

        lat = next((c for c in df.columns if types[c] == "latitude" and nun[c] >= 3), None)
        lon = next((c for c in df.columns if types[c] == "longitude" and nun[c] >= 3), None)
        self.latlon = (lat, lon) if lat and lon else None

        self.regions = {}
        for c in df.columns:
            if types[c] == "region" and 2 <= nun[c] <= 300 and not _ZIP_HINT.search(c):
                m = map_region(df[c])
                if m:
                    self.regions[c] = m

        self.hierarchy = []      # (parent, child)
        cand = [c for c in dims + wide if nun[c] >= 2]
        for parent in cand:
            if nun[parent] > 15:
                continue
            for child in cand:
                if child == parent or nun[child] <= nun[parent]:
                    continue
                sub = df[[parent, child]].dropna()
                if sub.empty:
                    continue
                per_child = sub.groupby(child, observed=True)[parent].nunique()
                if (per_child <= 1).mean() >= 0.98:
                    self.hierarchy.append((parent, child))
        self.nun = nun

    # ----- helpers shared with chart building
    def agg_of(self, measure: str | None) -> str:
        if measure is None:
            return "count"
        if self.panel:
            return "mean"
        return "sum" if ADDITIVE.search(measure) and not NOT_ADDITIVE.search(measure) else "mean"

    def column_values(self, col: str, drop_filled: bool = False) -> pd.Series:
        s = self.df[col]
        if drop_filled and col in self.filled:
            s = s.where(~self.filled[col])
        return s

    def choose_granularity(self, tv: pd.Series | None = None) -> str | None:
        tv = (self.tvals if tv is None else tv).dropna()
        if tv.nunique() < 3:
            return None
        best = "year"
        for gran, code in GRANULARITIES:                   # finest first
            per = tv.dt.to_period(code)
            span = (per.max() - per.min()).n + 1
            if span <= MAX_PERIODS and per.nunique() / span >= 0.6 and per.nunique() >= 3:
                return gran
        return best

    def periods(self, gran: str, tv: pd.Series | None = None) -> pd.Series:
        code = dict(GRANULARITIES)[gran]
        tv = self.tvals if tv is None else tv
        return tv.dt.to_period(code)

    def steady_groups(self, gran: str, measure: str | None) -> dict | None:
        """With one series per group (e.g. per stock or country), groups that start or stop partway
        change the average by themselves: a new expensive stock looks like a price rise. Averages over
        time therefore use only the groups with values in at least 80% of the periods, when at least
        10% of the groups have shorter records."""
        if not self.panel or measure is None or self.time is None:
            return None
        key = (gran, measure)
        cache = self.__dict__.setdefault("_steady", {})
        if key not in cache:
            per = self.periods(gran)
            ok = self.df[measure].notna() & per.notna()
            grp = self.df[self.ts.group_column].astype(str)
            cover = per[ok].groupby(grp[ok]).nunique()
            total = per[ok].nunique()
            keep = cover[cover >= 0.8 * total].index
            short = len(cover) - len(keep)
            cache[key] = ({"keep": set(keep), "kept": len(keep), "total": len(cover)}
                          if short >= max(1, 0.1 * len(cover)) and len(keep) >= 2 else None)
        return cache[key]

    def series(self, measure: str | None, gran: str, agg: str | None = None, mask=None,
               drop_filled: bool = False, color: str | None = None) -> pd.DataFrame:
        """Aggregate a measure by period (and optionally by a category). Columns: period, [color], value, n."""
        agg = agg or self.agg_of(measure)
        per = self.periods(gran)
        cols = {"period": per}
        if measure is not None:
            cols["v"] = self.column_values(measure, drop_filled)
        if color:
            cols["c"] = self.df[color]
        if self.w is not None:
            cols["w"] = self.w
        frame = pd.DataFrame(cols)
        if mask is not None:
            frame = frame[mask]
        steady = self.steady_groups(gran, measure) if (color is None and agg in ("mean", "median")) else None
        if steady:
            frame = frame[self.df.loc[frame.index, self.ts.group_column].astype(str).isin(steady["keep"])]
        frame = frame.dropna(subset=["period"] + (["c"] if color else []))
        keys = ["period"] + (["c"] if color else [])
        g = frame.groupby(keys, observed=True)
        if self.w is not None:
            out = wagg(frame, keys, "count" if measure is None else agg)
            if agg == "sum":
                out.loc[out["n"] == 0, "value"] = np.nan
        elif measure is None or agg == "count":
            out = g.size().rename("value").to_frame()
            out["n"] = out["value"]
        else:
            out = g["v"].agg([agg, "count"]).rename(columns={agg: "value", "count": "n"})
            if agg == "sum":
                out.loc[out["n"] == 0, "value"] = np.nan
        out = out.reset_index().sort_values(keys)
        return out


def wagg(frame: pd.DataFrame, keys, agg: str) -> pd.DataFrame:
    """Weighted aggregation of frame[v] by keys with weights frame[w]: weighted totals, weighted
    averages and weighted counts (the sum of the weights). Returns columns value and n (rows)."""
    if "v" in frame.columns and agg not in ("count",):
        f = frame[frame["v"].notna() & frame["w"].notna()]
        f = f.assign(vw=f["v"] * f["w"])
        g = f.groupby(keys, observed=True)
        out = pd.DataFrame({"n": g.size()})
        if agg == "sum":
            out["value"] = g["vw"].sum()
        elif agg == "mean":
            out["value"] = g["vw"].sum() / g["w"].sum()
        else:
            out["value"] = g["v"].agg(agg)      # medians stay unweighted
    else:
        f = frame[frame["w"].notna()]
        g = f.groupby(keys, observed=True)
        out = pd.DataFrame({"value": g["w"].sum().astype(float), "n": g.size()})
    return out[["value", "n"]]


def trim_sparse(s: pd.DataFrame) -> tuple[pd.DataFrame, list]:
    """Leave out first and last periods with very few records (under a tenth of the typical period),
    because a handful of rows cannot stand for a whole period: 1 game in 2020 is not a 'drop'.
    Returns the trimmed series and the labels of the periods left out."""
    if len(s) < 5 or "n" not in s.columns:
        return s, []
    med = float(s["n"].median())
    if med < 20:
        return s, []
    keep, dropped = s, []
    while len(keep) > 3 and keep["n"].iloc[0] < 0.1 * med:
        dropped.append(keep["period"].iloc[0])
        keep = keep.iloc[1:]
    while len(keep) > 3 and keep["n"].iloc[-1] < 0.1 * med:
        dropped.append(keep["period"].iloc[-1])
        keep = keep.iloc[:-1]
    return keep, dropped


def small_note(n_group: int, n_total: int) -> str:
    """' (65 rows)' after a group named in a headline when it holds under 1% of the rows."""
    if n_total >= 200 and n_group < 0.01 * n_total:
        return f" ({n_group:,} row{'s' if n_group != 1 else ''})"
    return ""


def _spearman(a: pd.Series, b: pd.Series) -> float:
    ok = a.notna() & b.notna()
    if ok.sum() < 5:
        return float("nan")
    x, y = a[ok].rank(), b[ok].rank()
    if x.std() == 0 or y.std() == 0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def complete_periods(ctx: Context, s: pd.DataFrame, gran: str, agg: str) -> pd.DataFrame:
    """For totals, drop a first or last period that is only partly covered by the data."""
    if agg != "sum" or len(s) < 4 or ctx.tvals is None or gran == "day":
        return s
    days = ctx.tvals.dt.normalize()
    per = ctx.periods(gran)
    cover = days.groupby(per).nunique()
    med = cover.median()
    keep = s.copy()
    for p in (keep["period"].iloc[0], keep["period"].iloc[-1]):
        if cover.get(p, med) < 0.5 * med:
            keep = keep[keep["period"] != p]
    return keep


def trend_numbers(ctx: Context, measure: str | None, drop_filled: bool = False, gran: str | None = None,
                  agg: str | None = None, mask=None) -> dict | None:
    """Overall change of a measure over time and how it was measured."""
    if ctx.time is None:
        return None
    gran = gran or ctx.choose_granularity()
    if gran is None:
        return None
    agg = agg or ctx.agg_of(measure)
    s = ctx.series(measure, gran, agg, mask=mask, drop_filled=drop_filled).dropna(subset=["value"])
    s = complete_periods(ctx, s, gran, agg)
    s, sparse = trim_sparse(s)
    if len(s) < 3:
        return None
    vals = s["value"].to_numpy(dtype=float)
    labels = [period_label(p, gran) for p in s["period"]]
    years = s["period"].map(lambda p: p.start_time.year)
    how, basis = None, None
    word = "totals" if agg in ("sum", "count") else "averages"
    if gran == "year":
        start, end, how = vals[0], vals[-1], (labels[0], labels[-1])
        basis = f"yearly {word}"
    elif years.nunique() >= 2 and gran in ("quarter", "month", "week", "day"):
        per_year = s.groupby(years)["value"].agg(["sum" if agg in ("sum", "count") else "mean", "size"])
        expected = {"quarter": 4, "month": 12, "week": 52, "day": 365}[gran]
        full = per_year[per_year["size"] >= 0.75 * expected]
        if len(full) >= 2:
            col = per_year.columns[0]
            first, last = full.iloc[0], full.iloc[-1]
            if col == "sum" and min(first["size"], last["size"]) < expected:
                # a year with missing periods: compare the average per period, not the totals
                start, end = first[col] / first["size"], last[col] / last["size"]
                basis = f"average {gran}ly totals in each year"
            else:
                start, end = float(first[col]), float(last[col])
                basis = f"yearly {word}"
            how = (str(full.index[0]), str(full.index[-1]))
    if how is None:
        k = max(1, len(vals) // 5)
        start, end = float(np.mean(vals[:k])), float(np.mean(vals[-k:]))
        how = (labels[0], labels[-1]) if k == 1 else (f"the first {k} {gran}s", f"the last {k}")
        basis = f"{gran}ly {word}" if gran != "day" else f"daily {word}"
    pct = (end - start) / abs(start) if start not in (0, 0.0) and np.isfinite(start) else float("nan")
    rho = _spearman(pd.Series(np.arange(len(vals)), dtype=float), pd.Series(vals))
    diffs = np.diff(vals)
    i_up, i_dn = int(np.nanargmax(diffs)), int(np.nanargmin(diffs))
    return {"sparse_left_out": [period_label(p, gran) for p in sparse],
            "gran": gran, "agg": agg, "start": start, "end": end, "pct": pct, "rho": rho, "from": how[0],
            "to": how[1], "basis": basis, "n_periods": len(vals), "largest_rise": {"period": labels[i_up + 1], "change": float(diffs[i_up])},
            "largest_drop": {"period": labels[i_dn + 1], "change": float(diffs[i_dn])}}


def group_numbers(ctx: Context, dim: str, measure: str | None, drop_filled: bool = False, top: int | None = None,
                  mask=None) -> dict | None:
    """How a measure differs between the categories of one column."""
    agg = ctx.agg_of(measure)
    frame = pd.DataFrame({"c": ctx.df[dim]})
    if measure is not None:
        frame["v"] = ctx.column_values(measure, drop_filled)
    if ctx.w is not None:
        frame["w"] = ctx.w
    if mask is not None:
        frame = frame[mask]
    frame = frame.dropna()
    if frame.empty or frame["c"].nunique() < 2:
        return None
    if measure is not None and agg in ("mean", "median"):
        sizes = frame["c"].value_counts()
        min_n = 10 if len(frame) >= 1000 else 3
        small = sizes[sizes < min_n].index
        if len(small) and len(sizes) - len(small) >= 2:
            frame = frame[~frame["c"].isin(small)]   # averages of a handful of rows are not compared
    g = frame.groupby("c", observed=True)
    sizes = g.size()
    if measure is None:
        vals = (g["w"].sum() if ctx.w is not None else g.size()).astype(float)
        eta2 = float("nan")
    else:
        vals = (wagg(frame, "c", agg)["value"] if ctx.w is not None else g["v"].agg(agg)).astype(float)
        means = g["v"].mean()
        counts = g.size()
        grand = frame["v"].mean()
        ss_tot = float(((frame["v"] - grand) ** 2).sum())
        ss_bet = float((counts * (means - grand) ** 2).sum())
        eta2 = ss_bet / ss_tot if ss_tot > 0 else 0.0
    vals = vals.sort_values(ascending=False)
    total = float(vals.sum()) if agg in ("sum", "count") else float("nan")
    k = len(vals)
    share_top = float(vals.iloc[0] / total) if agg in ("sum", "count") and total > 0 else float("nan")
    conc = (share_top - 1 / k) / (1 - 1 / k) if np.isfinite(share_top) and k > 1 else 0.0
    shown = vals.head(top) if top else vals
    return {"agg": agg, "values": shown, "all": vals, "eta2": eta2, "total": total, "share_top": share_top,
            "concentration": max(0.0, conc), "top": str(vals.index[0]), "bottom": str(vals.index[-1]),
            "levels": k, "top_rows": int(sizes[vals.index[0]]), "bottom_rows": int(sizes[vals.index[-1]]),
            "rows": int(len(frame))}


# ---------------------------------------------------------------- insights
_CODED = re.compile(r"-?\d+(\.\d+)?|yes|no|true|false|y|n|t|f|[a-z]", re.I)


def lab(dim: str, value) -> str:
    """A category label that reads well in a sentence: codes such as 1, Yes or C are shown with their
    column ('status = 1', 'PhoneService = Yes'), because 'Yes has the highest...' says nothing."""
    v = str(value)
    return f"{dim} = {v}" if _CODED.fullmatch(v.strip()) else v


def with_agg(m: str, agg: str, capital: bool = False) -> str:
    """'total Sales', 'average age' - without doubling a word the column name already has ('total')."""
    word = {"sum": "total", "mean": "average", "median": "median"}.get(agg, "")
    same = {"sum": ("total", "sum"), "mean": ("average", "avg", "mean"), "median": ("median",)}.get(agg, ())
    low = str(m).lower()
    out = m if any(low == w or re.match(rf"{w}[\s_-]", low) for w in same) or not word else f"{word} {m}"
    return out[:1].upper() + out[1:] if capital else out


def _agg_word(agg: str) -> str:
    return {"sum": "total", "mean": "average", "count": "number of rows"}[agg]


def analyze(ctx: Context) -> list[Insight]:
    out: list[Insight] = []
    df = ctx.df

    # trends
    if ctx.time is not None:
        for m in ctx.measures + ([] if ctx.panel else [None]):
            t = trend_numbers(ctx, m)
            if not t:
                continue
            name = m or "Number of rows"
            pct, rho = t["pct"], t["rho"]
            if not np.isfinite(pct):
                continue
            flat = abs(pct) < 0.03 or (np.isfinite(rho) and abs(rho) < 0.2 and abs(pct) < 0.1)
            word = "stayed about the same" if flat else ("rose" if pct > 0 else "fell")
            title = (f"{name} {word} from {t['from']} to {t['to']}" if flat
                     else f"{name} {word} {nice(abs(pct), pct=True)} from {t['from']} to {t['to']}")
            text = (f"{name} {word}" + ("" if flat else f" by {nice(abs(pct), pct=True)}")
                    + f" from {t['from']} to {t['to']} (comparing {t['basis']}); the largest rise from one "
                    f"{t['gran']} to the next was in {t['largest_rise']['period']}.")
            if t.get("sparse_left_out"):
                text += (f" {', '.join(t['sparse_left_out'])} {'has' if len(t['sparse_left_out']) == 1 else 'have'}"
                         f" very few rows and {'is' if len(t['sparse_left_out']) == 1 else 'are'} not compared.")
            strength = (0.6 * (abs(rho) if np.isfinite(rho) else 0) + 0.4 * min(1.0, abs(pct) / 0.5))
            score = 0.15 if flat else strength
            if m is None:
                score *= 0.6
            out.append(Insight(f"trend:{name}", "trend", [ctx.time] + ([m] if m else []), round(score, 3),
                               title, text, {k: v for k, v in t.items()}))

    # correlations
    ms = ctx.measures
    sample = df[ms].sample(min(len(df), 20000), random_state=0) if len(ms) >= 2 else None
    for i, a in enumerate(ms):
        for b in ms[i + 1:]:
            r = _spearman(sample[a], sample[b])
            if not np.isfinite(r) or abs(r) < 0.3:
                continue
            strength = "strongly" if abs(r) >= 0.7 else ("clearly" if abs(r) >= 0.5 else "weakly")
            direction = "rise together" if r > 0 else "move in opposite directions"
            same = abs(r) > 0.97
            title = (f"{a} and {b} are nearly the same measure" if same
                     else f"{a} and {b} {strength} {direction}")
            text = f"{a} and {b} {direction} (rank correlation {r:.2f})."
            out.append(Insight(f"corr:{a}|{b}", "correlation", [a, b], round(abs(r) * (0.4 if same else 1.0), 3),
                               title, text, {"r": r}))

    # groups
    for dim in ctx.dims:
        for m in ctx.measures + [None]:
            g = group_numbers(ctx, dim, m)
            if not g:
                continue
            agg, vals = g["agg"], g["all"]
            if m is None:
                share = g["share_top"]
                score = 0.7 * g["concentration"]
                title = f"{lab(dim, g['top'])} makes up {nice(share, pct=True)} of " + \
                    ("the weighted total" if ctx.w is not None else "rows")
                text = (f"{lab(dim, g['top'])} is the most common {dim} ({nice(share, pct=True)} of rows); "
                        f"{lab(dim, g['bottom'])} is the least common.")
                out.append(Insight(f"share:{dim}", "share", [dim], round(score, 3), title, text,
                                   {"top": g["top"], "share": share, "levels": g["levels"]}))
                continue
            eta = g["eta2"]
            score = min(1.0, math.sqrt(max(eta, 0))) if np.isfinite(eta) else 0.0
            if np.isfinite(eta) and eta > 0.98:
                score *= 0.2   # the category fixes the measure (education vs education-num): nothing to learn
            top_lab = lab(dim, g["top"]) + small_note(g["top_rows"], g["rows"])
            if agg == "sum":
                score = max(score, g["concentration"])
                title = f"{top_lab} has the highest {with_agg(m, 'sum')}"
                text = (f"{lab(dim, g['top'])} has the highest {with_agg(m, 'sum')} ({nice(vals.iloc[0])}, "
                        f"{nice(g['share_top'], pct=True)} of the total) and {lab(dim, g['bottom'])} the lowest "
                        f"({nice(vals.iloc[-1])}).")
            else:
                title = f"{top_lab} has the highest {with_agg(m, 'mean')}"
                text = (f"{lab(dim, g['top'])} has the highest {with_agg(m, 'mean')} ({nice(vals.iloc[0])}) and "
                        f"{lab(dim, g['bottom'])} the lowest ({nice(vals.iloc[-1])}).")
            out.append(Insight(f"group:{dim}|{m}", "group", [dim, m], round(score, 3), title, text,
                               {"top": g["top"], "bottom": g["bottom"], "eta2": eta, "agg": agg,
                                "top_value": float(vals.iloc[0]), "bottom_value": float(vals.iloc[-1]),
                                "top_rows": g["top_rows"], "rows": g["rows"]}))

    # distributions and outliers
    out_flags = ctx.flags[ctx.flags["category"] == "outliers"] if len(ctx.flags) else ctx.flags
    for m in ctx.measures:
        v = df[m].dropna()
        if len(v) < 10:
            continue
        sk = float(v.skew())
        q1, q3 = float(v.quantile(0.25)), float(v.quantile(0.75))
        shape = ("skewed to the right (a few very large values)" if sk > 1 else
                 "skewed to the left (a few very small values)" if sk < -1 else "roughly symmetric")
        mode = v.mode().iloc[0]
        mode_share = float((v == mode).mean())
        if q1 == q3:
            rest = v[v != mode]
            title = f"{nice(mode_share, pct=True)} of {m} values are {nice(float(mode))}"
            text = (f"{nice(mode_share, pct=True)} of the {m} values are {nice(float(mode))}"
                    + (f"; the rest range from {nice(float(rest.min()))} to {nice(float(rest.max()))}." if len(rest)
                       else "."))
        else:
            title = f"Most {m} values are between {nice(q1)} and {nice(q3)}"
            text = f"Half of the {m} values are between {nice(q1)} and {nice(q3)}; the distribution is {shape}."
        out.append(Insight(f"dist:{m}", "distribution", [m], round(min(1.0, abs(sk) / 3) * 0.5 + 0.1, 3),
                           title, text, {"skew": sk, "q1": q1, "q3": q3, "median": float(v.median()),
                                         "mode": float(mode), "mode_share": mode_share}))
        if len(out_flags):
            k = int((out_flags["column"] == m).sum())
            share = k / max(len(v), 1)
            if share >= 0.005:
                pl = "s" if k != 1 else ""
                out.append(Insight(f"outliers:{m}", "outliers", [m], round(min(0.5, share * 10), 3),
                                   f"{k:,} unusual {m} value{pl}", f"{k:,} {m} value{pl} ({nice(share, pct=True)}) "
                                   f"{'were' if k != 1 else 'was'} flagged as unusual during cleaning; "
                                   f"{'they are' if k != 1 else 'it is'} kept and shown.",
                                   {"count": k, "share": share}))

    out.sort(key=lambda i: -i.score)
    ctx.insights = out
    return out


def measure_importance(ctx: Context) -> list[str]:
    """Measures ordered by how much the analysis found about them (used for KPI cards)."""
    score = {m: 0.0 for m in ctx.measures}
    for ins in ctx.insights:
        for c in ins.columns:
            if c in score:
                score[c] += ins.score
    for m in score:
        score[m] += 0.5 * ctx.quality.get(m, {}).get("score", 1.0)
        if ctx.agg_of(m) == "sum":
            score[m] += 1.0
    return sorted(score, key=lambda m: -score[m])


def box_reason(ctx: Context, dim: str, measure: str) -> dict | None:
    """Why a box plot would show something a bar chart of averages cannot ({"title", "why"}), or None.

    A bar chart is easier to read, so a box plot is chosen only when it is needed: a few categories
    (8 at most) with at least 20 rows each, a measure that is not mostly one value, and either
    (1) similar typical values (medians within half of the overall middle half) but spreads that
        differ at least four times, which averages would hide, or
    (2) skewed data where a few extreme values make a group look highest on average although its
        typical value (median) is in the lower half, half a middle-half or more below the highest."""
    cache = ctx.__dict__.setdefault("_box_reason", {})
    if (dim, measure) in cache:
        return cache[(dim, measure)]
    reason = None
    frame = pd.DataFrame({"c": ctx.df[dim], "v": ctx.column_values(measure)}).dropna()
    sizes = frame["c"].value_counts()
    keep = sizes[sizes >= 20].index
    if 2 <= len(keep) and ctx.nun.get(dim, 99) <= 8 and len(frame) \
            and frame["v"].value_counts(normalize=True).iloc[0] < 0.3:
        f = frame[frame["c"].isin(keep)]
        g = f.groupby("c", observed=True)["v"]
        iqr = (g.quantile(0.75) - g.quantile(0.25)).astype(float)
        med, mean = g.median().astype(float), g.mean().astype(float)
        spread = float(f["v"].quantile(0.75) - f["v"].quantile(0.25))
        skew = abs(float(f["v"].skew()))
        if spread > 0 and skew <= 2 and iqr.min() > 0 and iqr.max() >= 4 * iqr.min() \
                and med.max() - med.min() < 0.5 * spread:
            wide, narrow = lab(dim, iqr.idxmax()), lab(dim, iqr.idxmin())
            reason = {"title": f"{measure} varies {iqr.max() / iqr.min():.0f} times as much for {wide} as for {narrow}",
                      "why": f"the groups have similar typical {measure} but very different spreads, which a bar "
                             f"chart of averages would hide"}
        elif spread > 0 and skew > 2:
            top = mean.idxmax()
            if med.rank(ascending=False)[top] > len(med) / 2 and med.max() - med[top] >= 0.5 * spread:
                reason = {"title": f"{lab(dim, med.idxmax())} has the highest typical {measure}",
                          "why": f"a few extreme values make {lab(dim, top)} look highest on average, while "
                                 f"{lab(dim, med.idxmax())} has the highest median, so the medians and the extreme "
                                 f"values are shown instead of averages"}
    cache[(dim, measure)] = reason
    return reason


def summary_stats(ctx: Context) -> dict:
    out = {}
    for m in ctx.measures:
        v = ctx.df[m].dropna()
        out[m] = {"count": int(v.size), "mean": float(v.mean()), "median": float(v.median()),
                  "min": float(v.min()), "max": float(v.max()), "std": float(v.std()), "sum": float(v.sum()),
                  "agg": ctx.agg_of(m)}
        if ctx.w is not None:
            w = ctx.w.reindex(v.index)
            ok = w.notna()
            out[m]["sum"] = float((v[ok] * w[ok]).sum())
            out[m]["mean"] = float((v[ok] * w[ok]).sum() / w[ok].sum()) if w[ok].sum() > 0 else float("nan")
    return out
