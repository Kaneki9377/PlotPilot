"""Error injection and cleaning evaluation.

inject_errors() takes a real dataset and deliberately adds known problems,
returning the corrupted table and an answer key that records every change:

    missing       a value removed (blank, '?', 'NA' or 'N/A')
    number_text   a number rewritten as text ('$1,234.50', '1,234')
    date_format   a date rewritten in a different format ('2016-11-08', 'Nov 08, 2016')
    label         a category spelled differently (case, extra spaces, punctuation, swapped letters)
    outlier       a value multiplied by 10
    negative      a value that must be zero or more made negative
    duplicate     a whole row copied

evaluate() runs PlotPilot's cleaning on the corrupted table and scores it
against the answer key. fill_comparison() measures how close each fill method
gets to the true values that were removed.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .cleaning import CleaningConfig, Cleaner, clean, _NONNEG
from .parsing import parse_dates, parse_numbers
from .profiling import detect_time_series, detect_types, _YEAR_HINT, _ZIP_HINT

DEFAULT_RATES = {"missing": 0.05, "number_text": 0.02, "date_format": 0.03, "label": 0.02,
                 "outlier": 0.005, "negative": 0.003, "duplicate": 0.01}
PLACEHOLDER_STYLES = ["", "?", "NA", "N/A"]


@dataclass
class Injected:
    df: pd.DataFrame
    key: pd.DataFrame  # kind, row, column, true, injected


def _typed_truth(raw: pd.DataFrame, types: dict) -> dict:
    truth = {}
    for c, (t, _) in types.items():
        if t in ("numeric", "latitude", "longitude") or (t == "datetime" and _YEAR_HINT.match(c.strip())):
            truth[c] = parse_numbers(raw[c])[0]
        elif t == "datetime":
            truth[c] = parse_dates(raw[c])[0]
        else:
            truth[c] = raw[c].astype(object).map(lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else None)
    return truth


def _variant(label: str, rng: random.Random) -> str:
    kind = rng.choice(["upper", "lower", "spaces", "punct", "swap"])
    if kind == "upper" and label.upper() != label:
        return label.upper()
    if kind == "lower" and label.lower() != label:
        return label.lower()
    if kind == "spaces":
        return "  " + label.replace(" ", "  ") + " "
    if kind == "punct" and " " in label:
        return label.replace(" ", "-", 1)
    letters = [i for i in range(len(label) - 1) if label[i].isalpha() and label[i + 1].isalpha()
               and label[i] != label[i + 1]]
    if len(label) >= 7 and letters:
        i = rng.choice(letters[1:] or letters)
        return label[:i] + label[i + 1] + label[i] + label[i + 2:]
    return label.lower() if label.lower() != label else label.upper()


def inject_errors(raw: pd.DataFrame, rates: dict | None = None, seed: int = 42) -> Injected:
    """Corrupt a raw (all-text) table and return it with an answer key."""
    rates = {**DEFAULT_RATES, **(rates or {})}
    rng = random.Random(seed)
    base = Cleaner(raw, CleaningConfig())
    base.placeholders()
    base.whitespace()
    clean_raw = base.df
    types = detect_types(clean_raw)
    df = clean_raw.copy().astype(object)
    n = len(df)
    used: set = set()
    rows = []

    def pick(col, share, cond=None):
        cand = [i for i in df.index if pd.notna(df.at[i, col]) and (i, col) not in used and (cond is None or cond(i))]
        k = min(len(cand), max(1 if cand and share > 0 else 0, int(round(share * n))))
        chosen = rng.sample(cand, k) if k else []
        used.update((i, col) for i in chosen)
        return chosen

    for col, (t, _) in types.items():
        vals = df[col]
        if t == "numeric":
            nums = parse_numbers(vals)[0]
            for i in pick(col, rates["missing"]):
                style = rng.choice(PLACEHOLDER_STYLES)
                rows.append(("missing", i, col, df.at[i, col], style))
                df.at[i, col] = style
            for i in pick(col, rates["number_text"], lambda i: abs(nums[i]) >= 1 and nums[i] % 1 == 0 or
                          abs(nums[i]) >= 10):
                v = nums[i]
                orig = str(df.at[i, col])
                d = len(orig.split(".")[1]) if "." in orig else 0  # keep the original precision
                txt = f"${v:,.{d}f}" if rng.random() < 0.5 else f"{v:,.{d}f}"
                rows.append(("number_text", i, col, df.at[i, col], txt))
                df.at[i, col] = txt
            spread = nums.std()
            if spread and spread > 0:
                for i in pick(col, rates["outlier"], lambda i: nums[i] != 0):
                    v = nums[i] * 10 if abs(nums[i]) > spread else nums[i] + 10 * spread
                    rows.append(("outlier", i, col, df.at[i, col], f"{v:g}"))
                    df.at[i, col] = f"{v:g}"
            if _NONNEG.search(col) and (nums.dropna() >= 0).all():
                for i in pick(col, rates["negative"], lambda i: nums[i] > 0):
                    rows.append(("negative", i, col, df.at[i, col], f"{-nums[i]:g}"))
                    df.at[i, col] = f"{-nums[i]:g}"
        elif t == "datetime" and not _YEAR_HINT.match(col.strip()):
            dates = parse_dates(vals)[0]
            fmt = rng.choice(["%Y-%m-%d", "%b %d, %Y"])
            for i in pick(col, rates["date_format"], lambda i: pd.notna(dates[i])):
                txt = dates[i].strftime(fmt)
                if txt == df.at[i, col]:
                    continue
                rows.append(("date_format", i, col, df.at[i, col], txt))
                df.at[i, col] = txt
        elif t in ("categorical", "region") and not _ZIP_HINT.search(col):
            labels = vals.dropna()
            if labels.nunique() > 60 or labels.astype(str).str.len().mean() < 4:
                continue
            counts = labels.value_counts()
            common = set(counts[counts >= 20].index)
            for i in pick(col, rates["label"], lambda i: df.at[i, col] in common and len(str(df.at[i, col])) >= 4):
                v = _variant(str(df.at[i, col]), rng)
                if v == df.at[i, col]:
                    continue
                rows.append(("label", i, col, df.at[i, col], v))
                df.at[i, col] = v

    # duplicates: copy whole rows and insert them right after the original
    k = int(round(rates["duplicate"] * n))
    dup_src = sorted(rng.sample(list(df.index), k)) if k else []
    dup_rows = []
    order = []
    srcset = set(dup_src)
    for i in df.index:
        order.append(i)
        if i in srcset:
            order.append(("dup", i))
    out_rows = []
    for o in order:
        if isinstance(o, tuple):
            out_rows.append(df.loc[o[1]].tolist())
            dup_rows.append(len(out_rows) - 1)
        else:
            out_rows.append(df.loc[o].tolist())
    position = {}
    p = 0
    for o in order:
        if not isinstance(o, tuple):
            position[o] = p
        p += 1
    corrupted = pd.DataFrame(out_rows, columns=df.columns).astype(object)
    key = pd.DataFrame([(kind, position[i], c, true, inj) for kind, i, c, true, inj in rows] +
                       [("duplicate", r, None, None, None) for r in dup_rows],
                       columns=["kind", "row", "column", "true", "injected"])
    return Injected(corrupted, key)


def evaluate(raw: pd.DataFrame, injected: Injected, config: dict | None = None) -> dict:
    """Run cleaning on the corrupted table and score each error type against the answer key."""
    result = clean(injected.df, config)
    key = injected.key
    out = result.df
    flags = result.flags
    flagged_by = {}
    if len(flags):
        for cat, r, c in zip(flags["category"], flags["row"], flags["column"]):
            flagged_by.setdefault(cat, set()).add((r, c))
    types = result.types
    metrics = {}

    def truth_value(col, true_text):
        t = types[col][0]
        if t in ("numeric", "latitude", "longitude") or (t == "datetime" and _YEAR_HINT.match(col.strip())):
            return parse_numbers(pd.Series([true_text]))[0].iloc[0]
        if t == "datetime":
            return parse_dates(pd.Series([true_text]))[0].iloc[0]
        return str(true_text).strip()

    def same(a, b):
        if a is None or b is None or (isinstance(a, float) and np.isnan(a)) or pd.isna(a) or pd.isna(b):
            return False
        if isinstance(a, (float, int, np.floating, np.integer)):
            return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(b)))
        return a == b

    for kind in ["number_text", "date_format", "label"]:
        k = key[key["kind"] == kind]
        if k.empty:
            continue
        ok = 0
        for _, r in k.iterrows():
            if r["row"] in out.index and same(out.at[r["row"], r["column"]], truth_value(r["column"], r["true"])):
                ok += 1
        metrics[kind] = {"injected": int(len(k)), "repaired": ok, "repair_rate": round(ok / len(k), 3)}

    k = key[key["kind"] == "missing"]
    if not k.empty:
        recognized = filled = 0
        errs, scales = [], []
        for _, r in k.iterrows():
            row, col = r["row"], r["column"]
            if row not in out.index:
                continue
            was_filled = row in result.filled.get(col, set())
            if was_filled or pd.isna(out.at[row, col]):
                recognized += 1  # the placeholder was read as missing
            if was_filled:
                filled += 1
                tv = truth_value(col, r["true"])
                col_vals = out[col].astype(float)
                scale = col_vals.std() or 1.0
                errs.append(abs(float(out.at[row, col]) - tv) / scale)
        metrics["missing"] = {"injected": int(len(k)), "recognized": recognized,
                              "recognized_rate": round(recognized / len(k), 3), "filled": filled,
                              "fill_rate": round(filled / len(k), 3),
                              "fill_error_std_units": round(float(np.mean(errs)), 3) if errs else None}

    for kind, cat in [("outlier", "outliers"), ("negative", "invalid")]:
        k = key[key["kind"] == kind]
        if k.empty:
            continue
        cells = set(zip(k["row"], k["column"]))
        hit = len(cells & flagged_by.get(cat, set()))
        cols = set(k["column"])
        total_flags = len({(r, c) for r, c in flagged_by.get(cat, set()) if c in cols})
        metrics[kind] = {"injected": len(cells), "flagged": hit, "recall": round(hit / len(cells), 3),
                         "flags_in_same_columns": total_flags,
                         "precision": round(hit / total_flags, 3) if total_flags else None}

    k = key[key["kind"] == "duplicate"]
    if not k.empty:
        removed = set(injected.df.index) - set(out.index)
        dup_rows = set(k["row"])
        hit = len(removed & dup_rows)
        metrics["duplicate"] = {"injected": len(dup_rows), "removed": len(removed), "caught": hit,
                                "recall": round(hit / len(dup_rows), 3),
                                "precision": round(hit / len(removed), 3) if removed else None}
    return {"metrics": metrics, "summary": result.summary(), "time_series": result.time_series.to_dict()}


def fill_comparison(injected: Injected, methods: list[str], base_config: dict | None = None) -> dict:
    """Error of each fill method on the injected missing numeric values (in standard deviations)."""
    key = injected.key[injected.key["kind"] == "missing"]
    out = {}
    for m in methods:
        res0 = clean(injected.df, base_config)
        cols = [c for c, (t, _) in res0.types.items() if t == "numeric" and c in set(key["column"])]
        cfg = dict(base_config or {})
        cfg["missing_methods"] = {c: m for c in cols} if m != "auto" else {}
        res = clean(injected.df, cfg)
        errs, filled = [], 0
        for _, r in key.iterrows():
            row, col = r["row"], r["column"]
            if col not in cols or row not in res.df.index or row not in res.filled.get(col, set()):
                continue
            filled += 1
            tv = parse_numbers(pd.Series([r["true"]]))[0].iloc[0]
            scale = res.df[col].astype(float).std() or 1.0
            errs.append(abs(float(res.df.at[row, col]) - tv) / scale)
        total = int(key["column"].isin(cols).sum())
        out[m] = {"filled": filled, "of": total,
                  "mean_error_std_units": round(float(np.mean(errs)), 3) if errs else None}
    return out
