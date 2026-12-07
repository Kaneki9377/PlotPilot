"""Parse numbers and dates written in many different formats."""
from __future__ import annotations

import re
from datetime import datetime

import numpy as np
import pandas as pd

_CURRENCY = "$€£¥₹"
_THOUSANDS_RE = re.compile(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$")
_PLAIN_RE = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")

# Ordered candidate formats. Day-first and month-first versions of the same
# pattern are both listed; the column decides which wins (see parse_dates).
DATE_FORMATS = [
    "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M",
    "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y", "%d/%m/%y",
    "%m-%d-%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y %H:%M", "%d/%m/%Y %H:%M",
    "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%d-%b-%Y", "%d-%b-%y",
]
_DMY_PAIRS = {"%m/%d/%Y": "%d/%m/%Y", "%m/%d/%y": "%d/%m/%y", "%m-%d-%Y": "%d-%m-%Y",
              "%m/%d/%Y %H:%M": "%d/%m/%Y %H:%M"}


def map_unique(series: pd.Series, fn) -> pd.Series:
    """Apply fn once per distinct value and spread the results back (missing stays None).

    Columns repeat the same values many times (categories, dates), so this is much faster on large
    files than calling fn for every cell."""
    codes, uniq = pd.factorize(series, use_na_sentinel=True)
    out = np.empty(len(series), dtype=object)
    out[:] = None
    if len(uniq):
        mapped = np.empty(len(uniq), dtype=object)
        mapped[:] = [fn(v) for v in uniq]
        ok = codes >= 0
        out[ok] = mapped[codes[ok]]
    return pd.Series(out, index=series.index, dtype=object)


def strip_text(series: pd.Series) -> pd.Series:
    """Same as series.astype(str).str.strip(), computed once per distinct value."""
    return map_unique(series, lambda v: str(v).strip()).astype(str)


def parse_number(text) -> float:
    """Return a float for '1,200', '$3.50', '45%', '(12)' etc., or NaN."""
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return np.nan
    s = str(text).strip()
    if not s:
        return np.nan
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    s = s.strip(_CURRENCY).replace(" ", "")
    if s.startswith("-") and len(s) > 1 and s[1] in _CURRENCY:
        s = "-" + s[2:]
    if s.endswith("%"):
        s = s[:-1]
    if _THOUSANDS_RE.match(s):
        s = s.replace(",", "")
    if not _PLAIN_RE.match(s):
        return np.nan
    v = float(s)
    return -v if neg else v


def parse_numbers(series: pd.Series) -> tuple[pd.Series, float]:
    """Parse a text column as numbers. Returns (values, share of non-empty cells parsed)."""
    nonnull = series.dropna()
    if nonnull.empty:
        return pd.Series(np.nan, index=series.index, dtype="float64"), 0.0
    codes, uniq = pd.factorize(series, use_na_sentinel=True)
    parsed = np.array([parse_number(u) for u in uniq], dtype="float64")
    vals = np.full(len(series), np.nan)
    has = codes >= 0
    vals[has] = parsed[codes[has]]
    values = pd.Series(vals, index=series.index, dtype="float64")
    ok = values.notna().sum() / len(nonnull)
    return values, float(ok)


def _try_format(value: str, fmt: str):
    try:
        return datetime.strptime(value, fmt)
    except (ValueError, TypeError):
        return None


def parse_dates(series: pd.Series) -> tuple[pd.Series, float, dict]:
    """Parse a text column of dates written in mixed formats.

    Returns (datetimes, share of non-empty cells parsed, details). Ambiguous
    day/month dates such as 03/04/2025 are resolved using the rest of the
    column: if any value has a first part above 12 the column is day-first,
    if any has a second part above 12 it is month-first; otherwise month-first
    is assumed and the column is reported as ambiguous.
    """
    codes, raw_uniq = pd.factorize(series, use_na_sentinel=True)
    keys = [str(v).strip() for v in raw_uniq]
    key_counts = np.bincount(codes[codes >= 0], minlength=len(keys)) if len(keys) else np.array([], int)
    n_nonempty = int(sum(c for k, c in zip(keys, key_counts) if k != ""))
    details = {"formats": {}, "day_first": False, "ambiguous": False}
    if n_nonempty == 0:
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]"), 0.0, details
    uniq = list(dict.fromkeys(k for k in keys if k != ""))
    sample = uniq[:500]

    # Evidence for day-first vs month-first in slash/dash dates
    first_big = second_big = 0
    for v in sample:
        m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{2,4}", v)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            first_big += a > 12
            second_big += b > 12
    day_first = first_big > 0 and second_big == 0
    details["day_first"] = day_first
    details["ambiguous"] = first_big == 0 and second_big == 0 and any(
        re.match(r"^\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}", v) for v in sample)

    formats = list(DATE_FORMATS)
    if day_first:  # try day-first variants before month-first ones
        for mdy, dmy in _DMY_PAIRS.items():
            i, j = formats.index(mdy), formats.index(dmy)
            formats[i], formats[j] = formats[j], formats[i]

    # Rank formats by how many sample values they parse, so the dominant one is tried first
    scores = {f: sum(_try_format(v, f) is not None for v in sample[:200]) for f in formats}
    formats.sort(key=lambda f: -scores[f])

    mapping, used = {}, {}
    for v in uniq:
        parsed = None
        for f in formats:
            if scores[f] == 0:
                break
            parsed = _try_format(v, f)
            if parsed is not None:
                used[f] = used.get(f, 0) + 1
                break
        mapping[v] = parsed
    details["formats"] = used
    per_code = np.empty(len(keys), dtype=object)
    per_code[:] = [mapping.get(k) if k else None for k in keys]
    out = np.empty(len(series), dtype=object)
    out[:] = None
    has = codes >= 0
    out[has] = per_code[codes[has]]
    values = pd.to_datetime(pd.Series(out, index=series.index), errors="coerce")
    ok = values.notna().sum() / n_nonempty
    return values, float(ok), details
