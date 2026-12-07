"""Column profiling and semantic type detection.

Each column gets one semantic type, which decides how it is cleaned and charted:

    numeric      a measure (sales, temperature, rate)
    categorical  a limited set of labels (region, segment)
    datetime     dates or timestamps, including a plain "year" column
    latitude / longitude
    region       place names or codes (state, country, city, ZIP / postal code)
    identifier   unique keys (order ID, row number)
    text         free text (product names, comments)

The dataset as a whole is also checked for a time-series structure: a time
column plus numeric measures, optionally split into groups such as one series
per station, stock or country.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

import numpy as np
import pandas as pd

from .geo import map_region
from .parallel import pmap
from .parsing import parse_dates, parse_numbers, strip_text

SEMANTIC_TYPES = ["numeric", "categorical", "datetime", "latitude", "longitude",
                  "region", "identifier", "text"]

_ID_HINT = re.compile(r"(^|[^a-z])(id|key|uuid|guid)$|_id$|^row ?(id|number|no)$|(^|[^a-z])(number|no)$", re.I)
_CODE_HINT = re.compile(r"(code|fips|poc)$", re.I)
_LAT_HINT = re.compile(r"(^|[^a-z])(lat|latitude)([^a-z]|$)", re.I)
_LON_HINT = re.compile(r"(^|[^a-z])(lon|lng|long|longitude)([^a-z]|$)", re.I)
_REGION_HINT = re.compile(r"(state|country|city|county|province|region|zip|postal|postcode)", re.I)
_ZIP_HINT = re.compile(r"(zip|postal|postcode)", re.I)
_YEAR_HINT = re.compile(r"^(year|yr|fiscal ?year)$", re.I)
_DATE_HINT = re.compile(r"(date|time|day|month|timestamp|period)", re.I)
_RANK_HINT = re.compile(r"(^|[^a-z])(rank|ranking|position)([^a-z]|$)", re.I)
_PER_HINT = re.compile(r"(^|[^a-z])per([^a-z]|$)", re.I)
# whole-number parts of a date (arrival_date_year, week_number, day_of_month): labels, not measures
_DATE_PARTS = [
    ("year", re.compile(r"(^|[^a-z])(year|yr)s?([^a-z]|$)", re.I), 1800, 2100),
    ("quarter", re.compile(r"(^|[^a-z])(quarter|qtr)([^a-z]|$)", re.I), 1, 4),
    ("month", re.compile(r"(^|[^a-z])month([^a-z]|$)", re.I), 1, 12),
    ("week", re.compile(r"(^|[^a-z])week(_?(number|num|no|of_?year))?([^a-z]|$)", re.I), 1, 53),
    ("day", re.compile(r"(^|[^a-z])day(_?of_?(month|week|year))?([^a-z]|$)", re.I), 0, 31),
    ("hour", re.compile(r"(^|[^a-z])hour([^a-z]|$)", re.I), 0, 23),
]
# personal data: shown with a warning so users notice before sharing results
_PERSON_NAME_HINT = re.compile(r"(^|[^a-z])(customer|client|patient|employee|user|person|contact|student|"
                               r"first|last|full|given|family|sur)[ _-]?name([^a-z]|$)", re.I)
_PII_NAME_HINTS = [   # (kind, name pattern, check on the values; None = the name is enough)
    ("phone number", re.compile(r"(phone|mobile|cell|telephone)", re.I),
     lambda v: v.str.count(r"\d").mean() >= 7),
    ("street address", re.compile(r"(street|address)", re.I),
     lambda v: v.str.len().mean() >= 10 and v.str.contains(r"\d").mean() >= 0.5),
    ("date of birth", re.compile(r"(birth ?date|date ?of ?birth|(^|[^a-z])dob([^a-z]|$))", re.I), None),
    ("government ID", re.compile(r"((^|[^a-z])ssn([^a-z]|$)|social ?security|passport)", re.I), None),
]
_EMAIL_VALUE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
_PHONE_VALUE = re.compile(r"^\+?[\d\s().-]{7,}$")


@dataclass
class ColumnProfile:
    name: str
    semantic_type: str
    reason: str
    count: int
    missing: int
    missing_pct: float
    unique: int
    stats: dict = field(default_factory=dict)
    top_values: list = field(default_factory=list)
    pii: str | None = None        # kind of personal data the column seems to hold, if any

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TimeSeriesInfo:
    is_time_series: bool = False
    time_column: str | None = None
    group_column: str | None = None
    frequency: str | None = None
    median_step_days: float | None = None
    business_days_only: bool = False
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _nonempty(series: pd.Series) -> pd.Series:
    s = series.dropna()
    if s.dtype == object or pd.api.types.is_string_dtype(s):
        s = s[strip_text(s) != ""]
    return s


def _date_part(name: str, v: pd.Series) -> str | None:
    """The date part a whole-number column holds (year, month, week ...), judged by its name and range."""
    if _PER_HINT.search(name) or not (v % 1 == 0).all():
        return None
    for part, pattern, lo, hi in _DATE_PARTS:
        if pattern.search(name) and v.between(lo, hi).all():
            return part
    return None


def personal_data(name: str, values: pd.Series, by_value: bool = True) -> str | None:
    """Kind of personal data a column seems to hold ('personal name', 'e-mail address', ...), or None.
    Dates are judged by name only: '2024-01-02' would otherwise look like a phone number."""
    if _PERSON_NAME_HINT.search(name):
        return "personal name"
    sample = values.dropna().astype(str).str.strip()
    sample = sample[sample != ""].head(500)
    for kind, pattern, check in _PII_NAME_HINTS:
        if pattern.search(name) and (check is None or (by_value and len(sample) and check(sample))):
            return kind
    if not by_value:
        return None
    if len(sample) >= 5:
        if sample.str.match(_EMAIL_VALUE).mean() >= 0.5:
            return "e-mail address"
        if sample.str.match(_PHONE_VALUE).mean() >= 0.8 and sample.str.count(r"\d").mean() >= 7 \
                and sample.str.contains(r"[\s().-]").mean() >= 0.5:
            return "phone number"
    return None


def detect_type(name: str, series: pd.Series, n_rows: int) -> tuple[str, str]:
    """Return (semantic_type, reason) for a raw text column."""
    values = _nonempty(series)
    if values.empty:
        return "text", "column is empty"
    text = strip_text(values)
    n_unique = text.nunique()
    unique_ratio = n_unique / max(len(text), 1)

    nums, num_ok = parse_numbers(text)
    is_numeric = num_ok >= 0.95

    if is_numeric:
        v = nums.dropna()
        if _LAT_HINT.search(name) and v.between(-90, 90).mean() > 0.95:
            return "latitude", "numeric column named like a latitude"
        if _LON_HINT.search(name) and v.between(-180, 180).mean() > 0.95:
            return "longitude", "numeric column named like a longitude"
        if _ZIP_HINT.search(name):
            return "region", "ZIP / postal code column"
        if _YEAR_HINT.match(name.strip()) and v.between(1800, 2100).all() and (v % 1 == 0).all():
            return "datetime", "whole numbers between 1800 and 2100 in a column named year"
        part = _date_part(name, v)
        if part:
            return "categorical", f"whole numbers that give the {part} of a date, not a measure"
        if _ID_HINT.search(name) and unique_ratio >= 0.5:
            return "identifier", "named like an ID and mostly unique"
        if _CODE_HINT.search(name):
            return "categorical", "numeric codes (named like a code), not a measure"
        if _RANK_HINT.search(name) and (v % 1 == 0).all() and v.min() >= 0 and unique_ratio >= 0.5:
            return "identifier", "a ranking (a position in a list), not a measure"
        if (v % 1 == 0).all() and len(v) >= 50 and v.iloc[0] in (0, 1) and (v.diff().dropna() == 1).all():
            return "identifier", "consecutive whole numbers (a row counter)"
        if n_unique <= 2 and len(v) >= 20 and set(v.unique()) <= {0, 1}:
            return "categorical", "only the values 0 and 1 (a yes/no flag)"
        return "numeric", f"{num_ok:.0%} of values are numbers"

    if _DATE_HINT.search(name) or text.str.contains(r"\d", regex=True).mean() > 0.9:
        dates, date_ok, _ = parse_dates(text)
        if date_ok >= 0.9:
            return "datetime", f"{date_ok:.0%} of values are dates"

    if _LAT_HINT.search(name) or _LON_HINT.search(name):
        return "text", "named like a coordinate but not numeric"
    if _REGION_HINT.search(name):
        return "region", "named like a place (state, country, city, region)"
    if 5 <= n_unique <= 300:
        # place values in a column without a place-like name, e.g. 'abbrev' holding AL, AK, AZ ...
        geo = map_region(text, min_share=0.9)
        if geo and len(set(geo["codes"].values())) >= 5:
            where = "U.S. states" if geo["scope"] == "usa" else "countries"
            return "region", f"{geo['matched']:.0%} of values are {where}"
    if _ID_HINT.search(name) and (unique_ratio >= 0.3 or n_unique > 50):
        return "identifier", "named like an ID"
    avg_len = text.str.len().mean()
    if unique_ratio >= 0.95 and len(text) >= 50 and avg_len <= 40 and text.str.contains(r"\d").mean() > 0.5:
        return "identifier", "almost every value is unique and contains digits"
    if n_unique <= max(50, int(0.02 * n_rows)) and avg_len <= 60:
        return "categorical", f"{n_unique} distinct label{'' if n_unique == 1 else 's'}"
    return "text", "many distinct free-text values"


def profile_column(name: str, raw: pd.Series, semantic_type: str, reason: str) -> ColumnProfile:
    values = _nonempty(raw)
    n = len(raw)
    missing = n - len(values)
    prof = ColumnProfile(name=name, semantic_type=semantic_type, reason=reason, count=int(len(values)),
                         missing=int(missing), missing_pct=round(100 * missing / max(n, 1), 2),
                         unique=int(values.astype(str).nunique()))
    text = strip_text(values)
    if semantic_type in ("text", "identifier", "categorical", "datetime"):
        prof.pii = personal_data(name, text, by_value=semantic_type != "datetime")
    if semantic_type in ("numeric", "latitude", "longitude"):
        nums, _ = parse_numbers(text)
        v = nums.dropna()
        if not v.empty:
            prof.stats = {"min": float(v.min()), "max": float(v.max()), "mean": float(v.mean()),
                          "median": float(v.median()), "std": float(v.std()) if len(v) > 1 else 0.0,
                          "skew": float(v.skew()) if len(v) > 2 else 0.0}
    elif semantic_type == "datetime":
        if _YEAR_HINT.match(name.strip()):
            nums, _ = parse_numbers(text)
            prof.stats = {"min": str(int(nums.min())), "max": str(int(nums.max()))}
        else:
            d, _, det = parse_dates(text)
            d = d.dropna()
            if not d.empty:
                prof.stats = {"min": str(d.min().date()), "max": str(d.max().date()),
                              "day_first": det["day_first"], "ambiguous": det["ambiguous"]}
    if semantic_type in ("categorical", "region", "text", "identifier"):
        vc = text.value_counts().head(5)
        prof.top_values = [[str(k), int(c)] for k, c in vc.items()]
    return prof


def detect_types(df: pd.DataFrame, overrides: dict | None = None,
                 parallel: bool = False) -> dict[str, tuple[str, str]]:
    """Type of every column. Columns are independent, so large tables use all cores (see parallel.py)."""
    overrides = overrides or {}
    todo = [c for c in df.columns if not (c in overrides and overrides[c] in SEMANTIC_TYPES)]
    found = dict(zip(todo, pmap(detect_type, todo, [df[c] for c in todo], [len(df)] * len(todo),
                                enabled=parallel, cells=len(df) * len(todo))))
    return {c: found[c] if c in found else (overrides[c], "set by the user") for c in df.columns}


def time_values(name: str, series: pd.Series) -> pd.Series:
    """Datetime values for a time column (a year column becomes 1 January of that year)."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return series
    if _YEAR_HINT.match(name.strip()):
        nums, _ = parse_numbers(series.astype(object))
        return pd.to_datetime(nums.round().astype("Int64").astype(str), format="%Y", errors="coerce")
    d, _, _ = parse_dates(series.astype(object))
    return d


def detect_time_series(df: pd.DataFrame, types: dict[str, tuple[str, str]]) -> TimeSeriesInfo:
    """Decide whether the table is a time series, and if so which column groups it."""
    time_cols = [c for c, (t, _) in types.items() if t == "datetime"]
    measures = [c for c, (t, _) in types.items() if t == "numeric"]
    if not time_cols or not measures:
        return TimeSeriesInfo(reason="no time column with numeric measures")

    candidates = [c for c, (t, _) in types.items()
                  if t in ("categorical", "region", "identifier") and 2 <= df[c].nunique() <= max(2, len(df) // 3)]
    best: TimeSeriesInfo | None = None
    for tcol in time_cols:
        t = time_values(tcol, df[tcol])
        valid = t.notna()
        if valid.sum() < 5:
            continue
        if t[valid].duplicated().mean() <= 0.1:
            best = TimeSeriesInfo(True, tcol, None, reason=f"'{tcol}' has one row per time point")
            break
        # Look for a grouping column that makes (group, time) unique
        options = []
        for g in candidates:
            keys = pd.DataFrame({"g": df.loc[valid, g].astype(str), "t": t[valid]})
            dup = keys.duplicated().mean()
            per_group = keys.groupby("g")["t"].nunique().median()
            if dup <= 0.05 and per_group >= 3:
                options.append((df[g].nunique(), g))
        if options:
            options.sort()
            g = options[0][1]
            best = TimeSeriesInfo(True, tcol, g, reason=f"one row per '{g}' and '{tcol}'")
            break
    if best is None:
        return TimeSeriesInfo(reason="time values repeat (records such as transactions, not a series)")
    if not _regular(df, best):
        return TimeSeriesInfo(reason=f"'{best.time_column}' is irregular, so rows are records (e.g. orders), "
                                     "not a series measured at regular times")

    t = time_values(best.time_column, df[best.time_column])
    if best.group_column:
        steps = (pd.DataFrame({"g": df[best.group_column].astype(str), "t": t}).dropna()
                 .sort_values(["g", "t"]).groupby("g")["t"].diff().dropna())
    else:
        steps = t.dropna().sort_values().diff().dropna()
    if not steps.empty:
        days = steps.dt.total_seconds().median() / 86400
        best.median_step_days = round(float(days), 3)
        best.frequency = ("hourly" if days < 0.5 else "daily" if days < 1.5 else
                          f"every {round(days)} days" if days < 6.5 else "weekly" if days < 8 else
                          "monthly" if 27 <= days <= 32 else "quarterly" if 88 <= days <= 93 else
                          "yearly" if 360 <= days <= 370 else f"every {round(days)} days")
        tt = t.dropna()
        if best.frequency == "daily" and len(tt) > 5:
            best.business_days_only = bool((tt.dt.day_of_week < 5).all())
    return best


def _regular(df: pd.DataFrame, info: TimeSeriesInfo) -> bool:
    """A series is measured at a steady cadence: most steps between consecutive
    time points (within a group) are close to the typical step."""
    t = time_values(info.time_column, df[info.time_column])
    frame = pd.DataFrame({"t": t, "g": df[info.group_column].astype(str) if info.group_column else ""}).dropna()
    steps = frame.sort_values(["g", "t"]).groupby("g")["t"].diff().dropna().dt.total_seconds()
    steps = steps[steps > 0]
    if len(steps) < 3:
        return False
    typical = steps.median()
    near = ((steps - typical).abs() <= 0.15 * typical) | (steps % typical == 0)
    return bool(near.mean() >= 0.6)


def profile_dataframe(df: pd.DataFrame, overrides: dict | None = None,
                      parallel: bool = True) -> tuple[list[ColumnProfile], TimeSeriesInfo]:
    types = detect_types(df, overrides, parallel)
    cols = list(df.columns)
    profiles = pmap(profile_column, cols, [df[c] for c in cols], [types[c][0] for c in cols],
                    [types[c][1] for c in cols], enabled=parallel, cells=df.size)
    return profiles, detect_time_series(df, types)
